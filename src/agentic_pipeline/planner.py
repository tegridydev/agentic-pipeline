"""Constrained natural-language graph proposals, never automatic execution."""
import asyncio
from .contracts import ConfigError,PipelineError,Pipeline,parse_json,canonical
from .schemas import validate
from .templates import TEXT_SCHEMA
from .workflows import plan

# The LLM can choose only allowlisted node kinds and prior node references.
# Paths, permissions, model, tool access and output schema are owned by the application.
KINDS=['normalise','deduplicate','identity','profile','hash','bundle','agent','merge']
SCHEMA={'type':'object','properties':{'steps':{'type':'array','minItems':1,'maxItems':8,'items':{'type':'object','properties':{'kind':{'type':'string','enum':KINDS},'parents':{'type':'array','minItems':1,'maxItems':8,'items':{'type':'integer','minimum':0,'maximum':8}},'objective':{'type':'string','maxLength':2000}},'required':['kind','parents','objective'],'additionalProperties':False}}},'required':['steps'],'additionalProperties':False}

async def generate(provider,data):
    objective=data.get('instruction','')
    if not isinstance(objective,str) or not objective.strip() or len(objective)>8000: raise ConfigError('Describe the workflow in the instructions field (1–8000 characters)')
    base=plan(data['source'],'Convert format',data['destination'],name=data.get('name','workflow')).snapshot()
    nodes=list(base['nodes'][:1]); model=data['model']
    messages=[{'role':'system','content':'Propose a small acyclic local data workflow. The input is index 0; steps are numbered from 1. Each step may depend only on earlier indices. Return only the provided JSON schema. No paths, SQL, network requests, tools or executable code. Use a bundle before a collection-level agent. Agent objective is plain task instructions. Final step is the output source.'},{'role':'user','content':canonical({'objective':objective,'input_format':data['source'].get('format','workspace file'),'collection_scope':data.get('scope','Each record'),'allowed_steps':KINDS})}]
    from .contracts import integer
    timeout=integer(data.get("planning_timeout",120),"planning timeout",5,600)
    tokens=integer(data.get("planning_tokens",2048),"planning tokens",128,8192)
    async with asyncio.timeout(timeout):
        response=await provider.chat(messages,tools=[],schema=SCHEMA,max_tokens=tokens)
    try:
        msg=response['message']; raw=msg['content'];
        if msg.get('tool_calls') or not isinstance(raw,str) or len(raw)>20000: raise ValueError('Invalid planning response')
        proposal=parse_json(raw); validate(proposal,SCHEMA)
        for i,step in enumerate(proposal['steps'],1):
            parents=step['parents'];kind=step['kind']
            if any(p>=i for p in parents) or len(set(parents))!=len(parents): raise ValueError('Invalid dependencies')
            cfg={}
            if kind=='bundle':cfg={'max_items':100}
            if kind=='agent':cfg={'model':model,'objective':step['objective'],'schema':TEXT_SCHEMA,'iterations':4,'repairs':1,'tools':[]}
            nodes.append({'id':f'step-{i}','kind':kind,'config':cfg,'depends_on':[nodes[j]['id'] for j in parents]})
        # Reject orphan branches, rather than execute hidden work unrelated to output.
        used=set(); pending=[nodes[-1]['id']]; lookup={n['id']:n for n in nodes}
        while pending:
            nid=pending.pop()
            if nid in used:continue
            used.add(nid);pending.extend(lookup[nid].get('depends_on',[]))
        if len(used)!=len(nodes):raise ValueError('Unused workflow branch')
        nodes.append({'id':'export','kind':'output','config':{'path':data['destination']},'depends_on':[nodes[-1]['id']]})
        base['nodes']=nodes
        return Pipeline.parse(parse_json(canonical(base)))
    except (ValueError,TypeError,KeyError,PipelineError): raise ConfigError('Model returned an invalid workflow proposal') from None
