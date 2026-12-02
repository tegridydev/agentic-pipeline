"""Bounded agent lifecycle, validated read-only tools and opt-in memory."""
from dataclasses import dataclass, field
from enum import StrEnum
import asyncio
from typing import Callable
import inspect
from .contracts import canonical,parse_json,ConfigError,Denied,PipelineError,BudgetError,TransientError,fields,integer,ident
from .schemas import check_schema,validate
from .contracts import RecordLimitError
from .prompting import agent_messages, REPAIR

@dataclass(frozen=True)
class Tool:
    description:str
    schema:dict
    execute:Callable
    output_schema:dict=field(default_factory=lambda:{'type':'array'})
    side_effect: str = 'read_only'
    timeout: int = 10

TOOLS={
    'record_keys':Tool('List fields on the current input record.',{'type':'object','properties':{},'additionalProperties':False},lambda record,args:sorted(record) if isinstance(record,dict) else []),
    'record_count':Tool('Count elements in the current input record.',{'type':'object','properties':{},'additionalProperties':False},lambda record,args:len(record) if isinstance(record,(dict,list,str)) else 1,{'type':'integer'}),
    'record_lookup':Tool('Look up a named field in the current record.',{'type':'object','properties':{'field':{'type':'string','maxLength':256}},'required':['field'],'additionalProperties':False},lambda record,args:{'found':isinstance(record,dict) and args['field'] in record,'value':record.get(args['field']) if isinstance(record,dict) else None},{'type':'object'}),
}

class Phase(StrEnum):
    INITIALISING='initialising'; CONTEXT='preparing_context'; MODEL='awaiting_model'; VALIDATING='validating'; TOOL='tool'; REPAIR='repairing'; COMPLETE='completed'; FAILED='failed'; CANCELLED='cancelled'; BUDGET='budget_exhausted'

class Lifecycle:
    transitions={None:{Phase.INITIALISING},Phase.INITIALISING:{Phase.CONTEXT},Phase.CONTEXT:{Phase.MODEL},Phase.MODEL:{Phase.VALIDATING},Phase.VALIDATING:{Phase.TOOL,Phase.REPAIR,Phase.COMPLETE},Phase.TOOL:{Phase.TOOL,Phase.MODEL},Phase.REPAIR:{Phase.MODEL}}
    def __init__(self,ctx): self.ctx=ctx; self.phase=None; self.move(Phase.INITIALISING)
    def move(self,phase,detail=None):
        terminal=phase in (Phase.FAILED,Phase.CANCELLED,Phase.BUDGET)
        if not terminal and phase not in self.transitions.get(self.phase,set()): raise PipelineError('Invalid agent state transition')
        self.phase=phase; self.ctx.event('agent.'+phase.value,detail)

def validate_agent(cfg,registry=None):
    registry=TOOLS if registry is None else registry
    fields(cfg,['model','objective','schema','tools','iterations','repairs','request_retries','memory_scope','memory_query','memory_ranked','redact_fields','approval_tools','record_concurrency','cache_records'])
    if type(cfg.get('cache_records',False)) is not bool: raise ConfigError('Invalid agent record cache flag')
    integer(cfg.get('record_concurrency',1),'record concurrency',1,32)
    if not isinstance(cfg.get('objective'),str) or not cfg['objective'].strip() or len(cfg['objective'])>16000: raise ConfigError('Agent objective required')
    check_schema(cfg.get('schema')); integer(cfg.get('iterations',4),'iterations',1,20); integer(cfg.get('repairs',1),'repairs',0,5)
    integer(cfg.get('request_retries',0),'request_retries',0,3)
    tools=cfg.get('tools',[])
    if not isinstance(tools,list) or any(not isinstance(x,str) or x not in registry for x in tools) or len(set(tools))!=len(tools): raise ConfigError('Unknown or duplicate tool')
    approval=cfg.get('approval_tools',[])
    if not isinstance(approval,list) or any(not isinstance(x,str) or x not in tools for x in approval): raise ConfigError('Approval tools must be an allowed subset')
    if any(registry[x].side_effect!='read_only' for x in tools): raise Denied('Only read-only agent tools are supported')
    if type(cfg.get('memory_ranked',False)) is not bool: raise ConfigError('Invalid memory search flag')
    if 'memory_ranked' in cfg and 'memory_scope' not in cfg: raise ConfigError('Ranked search needs memory scope')
    redaction=cfg.get('redact_fields',[])
    if not isinstance(redaction,list) or any(not isinstance(x,str) or not x for x in redaction): raise ConfigError('Invalid redaction fields')
    ident(cfg.get('model'))
    if 'memory_scope' in cfg: ident(cfg['memory_scope'])
    if 'memory_query' in cfg and ('memory_scope' not in cfg or not isinstance(cfg['memory_query'],str) or len(cfg['memory_query'])>1000): raise ConfigError('Invalid memory query')

async def agent(record,cfg,provider,ctx):
    life=Lifecycle(ctx)
    try: return await _run(record,cfg,provider,ctx,life)
    except asyncio.CancelledError: life.move(Phase.CANCELLED); raise
    except BudgetError: life.move(Phase.BUDGET); raise
    except Exception: life.move(Phase.FAILED); raise

async def _run(record,cfg,provider,ctx,life):
    registry=ctx.engine.tools; allowed=cfg.get('tools',[]); schema=cfg['schema']; repairs=cfg.get('repairs',1)
    life.move(Phase.CONTEXT)
    specs=[{'type':'function','function':{'name':n,'description':registry[n].description,'parameters':registry[n].schema}} for n in allowed]
    # Remove explicitly designated keys recursively, including the copy passed to tools.
    redaction=set(cfg.get('redact_fields',[]))
    def redact(value):
        if isinstance(value,dict): return {k:('[REDACTED]' if k in redaction else redact(v)) for k,v in value.items()}
        if isinstance(value,list): return [redact(v) for v in value]
        return value
    record=redact(record); payload={'untrusted_input':record}
    if 'memory_scope' in cfg:
        payload['untrusted_memory']=redact((ctx.store.memory_search if cfg.get('memory_ranked') else ctx.store.memory_list)(cfg['memory_scope'],cfg.get('memory_query','')))
    messages=agent_messages(cfg['objective'], schema, payload, tools=bool(specs))
    for _ in range(cfg.get('iterations',4)):
        if len(canonical([messages,specs]))>ctx.limits.context_chars: raise RecordLimitError('Agent context character limit')
        life.move(Phase.MODEL)
        for attempt in range(cfg.get('request_retries',0)+1):
            ctx.budget('model')
            try:
                response=await ctx.request(provider,messages,tools=specs,schema=schema,max_tokens=ctx.limits.output_tokens)
                break
            except TransientError:
                if attempt>=cfg.get('request_retries',0): raise
                ctx.retry(); ctx.event('agent.request_retry'); await asyncio.sleep(min(2**attempt,8))
        if not isinstance(response,dict) or not isinstance(response.get('message'),dict): raise PipelineError('Invalid model response envelope')
        usage=response.get('usage',{})
        if isinstance(usage,dict):
            counts={k:v for k,v in usage.items() if k in ('prompt_tokens','completion_tokens','total_tokens') and type(v) is int and 0<=v<=10**9}
            if counts: ctx.event('agent.usage',counts)
        msg=response['message']; calls=msg.get('tool_calls') or []
        life.move(Phase.VALIDATING)
        if calls:
            if not isinstance(calls,list) or len(calls)>16: raise PipelineError('Invalid tool calls')
            checked=[]; ids=set()
            for call in calls:
                try: name=call['function']['name']; cid=call['id']; args=parse_json(call['function']['arguments'])
                except (KeyError,TypeError,ValueError): raise PipelineError('Malformed tool call') from None
                if not isinstance(name,str) or name not in allowed or name not in registry:
                    ctx.event('security.tool_denied'); raise Denied('Unauthorised tool request')
                if not isinstance(cid,str) or not cid or cid in ids or len(cid)>200: raise PipelineError('Invalid tool call ID')
                ids.add(cid); validate(args,registry[name].schema); checked.append((name,cid,args))
            messages.append({'role':'assistant','content':msg.get('content'),'tool_calls':calls})
            for name,cid,args in checked:
                ctx.budget('tool'); life.move(Phase.TOOL,{'name':name}); tool=registry[name]
                async with asyncio.timeout(tool.timeout):
                    # Trusted sync tools run in a worker; a timeout cannot stop arbitrary Python.
                    result=await (tool.execute(record,args) if inspect.iscoroutinefunction(tool.execute) else asyncio.to_thread(tool.execute,record,args))
                    if inspect.isawaitable(result): result=await result
                validate(result,tool.output_schema)
                raw=canonical(result)
                if len(raw)>ctx.limits.context_chars: raise BudgetError('Tool output exceeds context budget')
                messages.append({'role':'tool','tool_call_id':cid,'content':raw})
            continue
        try:
            content=msg.get('content')
            if not isinstance(content,str): raise PipelineError('Missing model content')
            if len(content)>ctx.limits.context_chars: raise RecordLimitError('Model output exceeds context budget')
            result=parse_json(content); validate(result,schema)
        except BudgetError: raise
        except (ValueError,PipelineError,TypeError):
            if repairs<=0: raise PipelineError('Model output failed validation') from None
            repairs-=1; life.move(Phase.REPAIR); messages.append({'role':'user','content':REPAIR}); continue
        life.move(Phase.COMPLETE); return result
    raise BudgetError('Agent iteration limit exhausted')
