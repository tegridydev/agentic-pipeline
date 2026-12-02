"""Custom DAG scheduler. Each completed node is a durable checkpoint."""
from __future__ import annotations
import asyncio, json, hashlib, platform, re, time, math
from dataclasses import asdict, dataclass
from . import __version__
from pathlib import Path
from graphlib import TopologicalSorter,CycleError
from typing import AsyncIterator,Callable,Any
from .contracts import Pipeline,ConfigError,PipelineError,Denied,TransientError,ApprovalRequired,PauseRequested,BudgetError,canonical,fields,ident
from .storage import Store,Artifact
from .security import safe_path
from .processors import ingest,transform,export,format_of,FORMATS,OUTPUTS,hash_file
from .agents import agent,validate_agent
from .providers import Model,make_provider
from .schemas import check_schema,validate as validate_schema
from .agents import Tool, TOOLS
from .local_model import TinyClassifier,SCHEMA as TINY_SCHEMA
from .processors import input_files, EXTRA_PROCESSORS, validate_extra

@dataclass(frozen=True)
class Processor:
    execute: Callable[[Any, AsyncIterator[Any], dict], AsyncIterator[Any]]
    validate: Callable[[dict], None] = lambda cfg: fields(cfg,[])
    input_schema: dict | None = None
    output_schema: dict | None = None
    version: str = '1'


class Context:
    def __init__(self,engine,rid,node,limits): self.root=engine.root; self.store=engine.store; self.rid=rid; self.node=node; self.limits=limits; self.engine=engine
    def event(self,name,detail=None):
        self.store.event(self.rid,self.node.id,name,detail)
        if self.engine.on_event:
            try: self.engine.on_event(self.rid,self.node.id,name)
            except Exception: pass # Observers must not change execution semantics.
    async def request(self,provider,messages,**kwargs):
        if self.limits.total_tokens:
            # UTF-8 byte count plus framing and output allowance: conservative estimate,
            # not a provider-guaranteed token count.
            estimate=len(canonical([messages,kwargs.get('tools'),kwargs.get('schema')]).encode())+256+kwargs['max_tokens']
            self.store.reserve(self.rid,[('estimated_tokens',estimate,self.limits.total_tokens)])
        return await self._invoke(provider.chat,messages,**kwargs)
    async def embed(self,provider,texts):
        self.budget('model')
        if self.limits.total_tokens:
            estimate=len(canonical(texts).encode())+256
            self.store.reserve(self.rid,[('estimated_tokens',estimate,self.limits.total_tokens)])
        return await self._invoke(provider.embed,texts)
    async def _invoke(self,call,*args,**kwargs):
        key=self.node.config['model']; model=self.engine.models.get(key)
        slot=model.endpoint() if model and not model.external else key
        async with self.engine._provider_slots.setdefault(slot,asyncio.Semaphore(self.limits.provider_concurrency)):
            if model and model.min_request_interval_ms:
                async with self.engine._provider_locks.setdefault(key,asyncio.Lock()):
                    now=time.monotonic(); delay=self.engine._provider_next.get(key,now)-now
                    if delay>0: await asyncio.sleep(delay)
                    self.engine._provider_next[key]=time.monotonic()+model.min_request_interval_ms/1000
            return await call(*args,**kwargs)
    def retry(self): self.store.reserve(self.rid,[('retries',1,self.limits.total_retries)])
    def budget(self,kind): self.store.budget(self.rid,kind,self.limits.model_requests if kind=='model' else self.limits.tool_calls)

class Engine:
    def __init__(self,root:Path|str,models:dict|None=None,*,providers:dict|None=None,on_event=None):
        self.models={ident(k):Model.parse(v) for k,v in (models or {}).items()}
        self.root=Path(root).resolve(); self.root.mkdir(parents=True,exist_ok=True); self.store=Store(self.root)
        self.providers={"tiny-classifier":TinyClassifier(),**(providers or {})}; self.custom={}; self.on_event=on_event; self.tools=dict(TOOLS); self._provider_slots={}; self._provider_locks={}; self._provider_next={}; self._active=False
    def close(self): self.store.close()
    def register_processor(self,name,processor:Processor):
        ident(name)
        if name in self.custom or name in BUILTINS: raise ConfigError('Processor name already exists')
        for schema in (processor.input_schema,processor.output_schema):
            if schema is not None: check_schema(schema)
        self.custom[name]=processor
    def request_pause(self,rid: str): return self.store.control(rid,'pause')
    def request_cancel(self,rid: str): return self.store.control(rid,'cancel')
    def read_artifact(self,digest: str,limit: int=20):
        from .management import preview
        return preview(self.store,digest,limit)
    def manifest(self,rid: str):
        from .management import manifest
        return manifest(self.store,rid)
    def register_provider(self,name,provider):
        ident(name)
        if name in self.providers or name in self.models or not callable(getattr(provider,'chat',None)): raise ConfigError('Invalid or duplicate provider')
        self.providers[name]=provider
    def register_tool(self,name,tool:Tool):
        ident(name)
        if name in self.tools: raise ConfigError('Tool already registered')
        check_schema(tool.schema); check_schema(tool.output_schema)
        if tool.side_effect!='read_only' or type(tool.timeout) is not int or not 1<=tool.timeout<=120: raise ConfigError('Only bounded read-only tools are supported')
        self.tools[name]=tool
    def fingerprint(self,p):
        return {'engine':__version__,'python':platform.python_version(),'models':{k:asdict(v) for k,v in self.models.items() if any(n.kind in ('agent','hybrid_retrieve') and n.config['model']==k for n in p.nodes)},'inputs':{n.id:[(str(path.relative_to(self.root)),hash_file(path,self.root)) for path in input_files(self.root,n.config,p.limits)] for n in p.nodes if n.kind=='input'}}
    def validate(self,pipeline:Pipeline):
        # Reparse SDK objects as strictly as JSON configuration.
        return self._validate(Pipeline.parse(json.loads(canonical(pipeline.snapshot()))))
    def _validate(self,p):
        nodes={n.id:n for n in p.nodes}
        if len(nodes)!=len(p.nodes): raise ConfigError('Duplicate node ID')
        outputs=set()
        for n in p.nodes:
            if set(n.depends_on)-nodes.keys(): raise ConfigError('Unknown dependency')
            if n.kind!='input' and not n.depends_on: raise ConfigError('Non-input node requires dependency')
            if n.kind=='input' and n.depends_on: raise ConfigError('Input cannot have dependencies')
            if any(nodes[x].kind=='output' for x in n.depends_on): raise ConfigError('Output must be terminal')
            c=n.config
            if n.batch_size and n.kind not in BATCHABLE: raise ConfigError('Batch checkpointing requires a stateless built-in transform')
            if not n.batch_size and (n.record_errors!='stop' or n.record_retries): raise ConfigError('Record policies require batch_size')
            if n.kind=='input' and n.input_schema is not None: raise ConfigError('Input nodes have no upstream schema')
            for dep in n.depends_on:
                declared=nodes[dep].output_schema
                if declared and n.input_schema and declared['type']!=n.input_schema['type'] and not (declared['type']=='integer' and n.input_schema['type']=='number'): raise ConfigError('Incompatible node record types')
            if n.kind=='input' and c.get('format')=='artifact':
                fields(c,['format','digest']); a=self.store.descriptor(c.get('digest'))
                if a.size>p.limits.max_bytes or a.records>p.limits.max_records: raise BudgetError('Artifact input exceeds limits')
            elif n.kind=='input' and c.get('format')=='inline':
                fields(c,['format','text','records'])
                if ('text' in c)==('records' in c): raise ConfigError('Provide either inline text or records')
                if 'text' in c and not isinstance(c['text'],str): raise ConfigError('Inline text must be a string')
                if 'records' in c and not isinstance(c['records'],list): raise ConfigError('Inline records must be an array')
                if len(canonical(c).encode())>min(p.limits.max_bytes,1_000_000): raise BudgetError('Inline input too large')
            elif n.kind in ('input','output'):
                fields(c,['path','format','include','recursive','table','encoding'] if n.kind=='input' else ['path','format']); path=safe_path(self.root,c.get('path'),write=n.kind=='output'); fmt=format_of(path,c)
                if not isinstance(fmt,str) or fmt not in (FORMATS if n.kind=='input' else OUTPUTS): raise ConfigError('Unsupported format')
                if n.kind=='input':
                    if c.get('encoding','utf-8-sig') not in ('utf-8','utf-8-sig','utf-16','latin-1'): raise ConfigError('Unsupported input encoding')
                    if 'encoding' in c and fmt not in ('txt','md','csv','tsv','json','jsonl'): raise ConfigError('Encoding option unsupported for format')
                    if fmt!='directory' and ('include' in c or 'recursive' in c): raise ConfigError('Directory options require directory input')
                    if 'table' in c and (fmt!='sqlite' or not isinstance(c['table'],str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}',c['table'])): raise ConfigError('Invalid SQLite table option')
                    input_files(self.root,c,p.limits)
                if n.kind=='output':
                    if n.retries: raise ConfigError('Output retries prohibited')
                    if path in outputs: raise ConfigError('Duplicate output destination')
                    outputs.add(path)
            elif n.kind in ('normalise','merge','approval','identity'): fields(c,[])
            elif n.kind=='bundle':
                fields(c,['max_items']); from .contracts import integer
                integer(c.get('max_items',100),'bundle max items',1,10000)
            elif n.kind in ('select','deduplicate'):
                fields(c,['fields']); fs=c.get('fields')
                if (n.kind=='select' or 'fields' in c) and (not isinstance(fs,list) or not fs or any(not isinstance(x,str) for x in fs)): raise ConfigError('Invalid field list')
            elif n.kind=='rename':
                fields(c,['mapping']); m=c.get('mapping');
                if not isinstance(m,dict) or any(not isinstance(v,str) for v in m.values()): raise ConfigError('Invalid mapping')
            elif n.kind=='filter':
                fields(c,['field','equals']);
                if not isinstance(c.get('field'),str) or 'equals' not in c: raise ConfigError('Filter needs field and equals')
            elif n.kind=='validate': fields(c,['schema']); check_schema(c.get('schema'))
            elif n.kind=='join':
                from .contracts import integer
                fields(c,['left_key','right_key','mode','max_right_records'])
                if len(n.depends_on)!=2: raise ConfigError('Join requires exactly two ordered inputs')
                if any(not isinstance(c.get(k),str) or not c[k] for k in ('left_key','right_key')): raise ConfigError('Join requires left and right field names')
                if c.get('mode','inner') not in ('inner','left'): raise ConfigError('Unknown join mode')
                integer(c.get('max_right_records',10000),'right records',1,100000)
            elif n.kind in EXTRA_PROCESSORS: validate_extra(n.kind,c)
            elif n.kind=='hybrid_retrieve':
                from .contracts import integer
                fields(c,['model','query','limit','max_items','semantic_weight','persist_embeddings'])
                model=self.models.get(ident(c.get('model')))
                if not model or model.external or not model.embeddings: raise Denied('Hybrid retrieval requires a configured local embedding model')
                if type(c.get('persist_embeddings',False)) is not bool: raise ConfigError('Invalid embedding persistence flag')
                if c.get('persist_embeddings') and (model.protocol!='ollama' or not model.expected_digest): raise Denied('Persistent embeddings require a digest-pinned native Ollama model')
                if not isinstance(c.get('query'),str) or not 1<=len(c['query'])<=1000: raise ConfigError('Hybrid retrieval requires a query')
                integer(c.get('max_items',128),'candidate limit',1,256); integer(c.get('limit',5),'retrieval limit',1,100)
                weight=c.get('semantic_weight',.7)
                if type(weight) not in (int,float) or not math.isfinite(weight) or not 0<=weight<=1: raise ConfigError('Invalid semantic weight')
                if n.retries: raise ConfigError('Hybrid retrieval retries prohibited')
            elif n.kind=='agent':
                validate_agent(c,self.tools); model=self.models.get(c['model'])
                if model is None and c['model'] not in self.providers: raise ConfigError('Missing model connection')
                if c['model']=='tiny-classifier' and (c['schema']!=TINY_SCHEMA or c.get('tools') or 'memory_scope' in c): raise ConfigError('Tiny classifier requires its fixed schema and no tools')
                if model and p.local_only and model.external: raise Denied('External model prohibited by pipeline local_only policy')
                if model and model.external and 'memory_scope' in c: raise Denied('Persistent memory is local-only')
                if model and c.get('tools') and not model.tools: raise ConfigError('Provider tool capability disabled')
                if n.retries: raise ConfigError('Agent node retries prohibited; use bounded provider retry or explicit recovery')
            elif n.kind in self.custom:
                self.custom[n.kind].validate(c)
                if n.retries: raise ConfigError('Custom processor retries prohibited')
            else: raise ConfigError(f'Unknown node kind: {n.kind}')
        try: order=list(TopologicalSorter({n.id:n.depends_on for n in p.nodes}).static_order())
        except CycleError: raise ConfigError('Pipeline contains a cycle') from None
        return order
    async def run(self,pipeline,*,approved=False):
        if self._active: raise PipelineError("Engine already executing a run")
        pipeline=Pipeline.parse(json.loads(canonical(pipeline.snapshot())))
        self._validate(pipeline); fingerprint=self.fingerprint(pipeline); rid=self.store.create(pipeline)
        with self.store.ownership(rid):
            self.store.meta(rid,'fingerprint',fingerprint)
            return await self._execute(pipeline,rid,approved)
    async def resume(self,rid,*,approved=False):
        with self.store.ownership(rid):
            return await self._resume_owned(rid,approved)
    async def _resume_owned(self,rid,approved):
        run=self.store.run(rid); p=Pipeline.parse(json.loads(run['snapshot'])); self._validate(p)
        if any(n.kind in self.custom or (n.kind=='agent' and n.config['model'] in self.providers and n.config['model']!='tiny-classifier') for n in p.nodes): raise PipelineError('Resume requires versioned built-in execution components; trusted injected code is not fingerprinted')
        saved=self.store.meta(rid,'fingerprint')
        if saved is None or canonical(saved)!=canonical(self.fingerprint(p)): raise PipelineError('Input, model or runtime fingerprint changed or missing')
        self.store.recover_interrupted(rid)
        rows=self.store.node_rows(rid)
        for n in p.nodes:
            row=rows[n.id]
            if row['status']=='completed':
                a=Artifact(**json.loads(row['artifact'])); self.store.verify(a)
                if n.kind=='output':
                    manifest=next(self.store.records(a)); path=safe_path(self.root,manifest['path'],write=True)
                    if not path.is_file() or hash_file(path)!=manifest['sha256']: raise PipelineError('Export changed or missing')
            elif row['attempts'] and (n.kind in ('output','agent','hybrid_retrieve') or n.kind in self.custom):
                raise PipelineError('Uncertain side effects: start a new run after reviewing incomplete work')
        return await self._execute(p,rid,approved)
    async def _execute(self,p,rid,approved):
        if self._active: raise PipelineError('Engine already executing a run')
        self.store.claim(rid); self._active=True; self._provider_slots={}; self._provider_locks={}; self._provider_next={}; nodes={n.id:n for n in p.nodes}; rows=self.store.node_rows(rid)
        completed={k:Artifact(**json.loads(v['artifact'])) for k,v in rows.items() if v['status']=='completed'}
        skipped={k for k,v in rows.items() if v['status']=='skipped'}; failed=set(); pending=set(nodes)-completed.keys()-skipped; running={}
        async def do(n):
            ctx=Context(self,rid,n,p.limits); sources=[completed[d] for d in n.depends_on if d in completed]
            if (n.kind=='approval' or (n.kind=='agent' and n.config.get('approval_tools'))) and not approved:
                self.store.node(rid,n.id,'awaiting_approval'); ctx.event('approval.required'); raise ApprovalRequired('Run requires explicit approval')
            key=None
            if p.cache and not n.batch_size and n.kind in BUILTINS-{'input','output','agent','approval','hybrid_retrieve'}:
                key=hashlib.sha256(canonical([__version__,n.kind,n.config,n.input_schema,n.output_schema,[a.digest for a in sources],asdict(p.limits)]).encode()).hexdigest()
                cached=self.store.cache_get(key)
                if cached:
                    self.store.complete_node(rid,n.id,cached,p.limits,[a.digest for a in sources]); ctx.event('node.cache_hit'); return cached
            for attempt in range(n.retries+1):
                self.store.node(rid,n.id,'running'); ctx.event('node.running')
                try:
                    async with asyncio.timeout(n.timeout):
                        if (n.kind in ('identity','merge','approval') and len(sources)==1 and not n.batch_size
                            and n.input_schema is None and n.output_schema is None):
                            result=sources[0]
                            if result.size>p.limits.max_bytes or result.records>p.limits.max_records: raise BudgetError('Artifact limit exceeded')
                            self.store.verify(result)
                        else:
                            result=await (self._batch(ctx,n,sources,p) if n.batch_size else self.store.put(self._records(ctx,n,sources,p),p.limits))
                    if n.kind=='input':
                        expected=self.store.meta(rid,'fingerprint')['inputs'][n.id]
                        current=[(str(path.relative_to(self.root)),hash_file(path,self.root)) for path in input_files(self.root,n.config,p.limits)]
                        if canonical(expected)!=canonical(current): raise PipelineError('Input changed while reading')
                    if key: self.store.cache_put(key,result)
                    self.store.complete_node(rid,n.id,result,p.limits,[a.digest for a in sources]+([n.config['digest']] if n.kind=='input' and n.config.get('format')=='artifact' else []),reserved=n.kind=='output'); ctx.event('node.completed',{'records':result.records}); return result
                except PauseRequested:
                    self.store.node(rid,n.id,'paused'); ctx.event('node.paused'); raise
                except asyncio.CancelledError:
                    self.store.node(rid,n.id,'cancelled'); ctx.event('node.cancelled'); raise
                except TransientError:
                    if attempt<n.retries: ctx.retry(); ctx.event('node.retry'); await asyncio.sleep(min(2**attempt,8)); continue
                    self.store.node(rid,n.id,'failed',error='TransientError'); raise
                except Exception as exc:
                    # Store exception types, never arbitrary input values or provider bodies.
                    self.store.node(rid,n.id,'failed',error=type(exc).__name__); ctx.event('node.failed',{'error':type(exc).__name__}); raise
        status='failed'
        try:
            async with asyncio.timeout(p.limits.timeout):
                pausing=False
                while pending or running:
                    action=self.store.control(rid)
                    if action=='cancel': status='cancelled'; break
                    if action=='pause': pausing=True
                    if pausing and not running: status='paused'; break
                    for k in ([] if pausing else sorted(pending)):
                        if len(running)>=p.limits.concurrency: break
                        n=nodes[k]
                        if set(n.depends_on)&failed:
                            pending.remove(k); failed.add(k); self.store.node(rid,k,'blocked'); continue
                        if not set(n.depends_on)<=completed.keys()|skipped: continue
                        pending.remove(k)
                        cond=n.when
                        if (cond and (cond['node'] not in completed or completed[cond['node']].records<cond['min_records'])) or (n.depends_on and all(d in skipped for d in n.depends_on)):
                            skipped.add(k); self.store.node(rid,k,'skipped'); self.store.event(rid,k,'node.skipped'); continue
                        t=asyncio.create_task(do(n)); running[t]=k
                    if running:
                        done,_=await asyncio.wait(running,timeout=0.1,return_when=asyncio.FIRST_COMPLETED)
                        for t in done:
                            k=running.pop(t)
                            try: completed[k]=t.result()
                            except PauseRequested: pausing=True
                            except ApprovalRequired: raise
                            except Exception:
                                if p.on_error=='stop': raise
                                failed.add(k)
                    elif pending and not any(set(nodes[k].depends_on)<=completed.keys()|skipped|failed for k in pending): raise PipelineError('Scheduler stalled')
                else: status='paused' if pausing else ('completed_with_errors' if failed else 'completed')
                if status=='completed' and self.store.has_dead_letters(rid): status='completed_with_errors'
        except ApprovalRequired: status='awaiting_approval'
        except asyncio.CancelledError:
            status='cancelled'
            if self.store.control(rid)!='cancel': raise
        except Exception as exc:
            self.store.event(rid,None,'run.failed',{'error':type(exc).__name__})
        finally:
            for t in running: t.cancel()
            if running: await asyncio.gather(*running,return_exceptions=True)
            try: self.store.finish(rid,status)
            finally: self._active=False
        return self.inspect(rid)
    async def _batch(self,ctx,n,sources,p):
        # Only stateless deterministic nodes may resume within a stage. A committed
        # batch and its dead letters are written together, after artifact fsync.
        rows=self.store.batch_rows(ctx.rid,n.id); offset=0; parts=[]
        for item in rows:
            if item['ordinal']!=len(parts) or item['offset']<=offset: raise PipelineError('Invalid batch checkpoint')
            a=Artifact(**json.loads(item['artifact'])); self.store.verify(a); parts.append(a); offset=item['offset']
        count=offset; buffered=[]; failures=[]; buffer_bytes=0; since_flush=0; out_count=sum(a.records for a in parts); out_size=sum(a.size for a in parts)
        async def flush():
            nonlocal out_count,out_size,buffer_bytes,since_flush
            async def generate():
                for row in buffered: yield row
            a=await self.store.put(generate(),p.limits)
            out_count+=a.records; out_size+=a.size
            if out_count>p.limits.max_records or out_size>p.limits.max_bytes: raise BudgetError('Batch aggregate exceeds artifact limits')
            self.store.commit_batch(ctx.rid,n.id,len(parts),count,a,failures,n.max_failed_records)
            parts.append(a); buffered.clear(); failures.clear(); buffer_bytes=0; since_flush=0; ctx.event('node.batch_committed',{'offset':count})
            if self.store.control(ctx.rid)=='pause': raise PauseRequested('Paused at committed batch boundary')
            await asyncio.sleep(0)
        seen=0
        for source in sources:
            for row in self.store.records(source):
                seen+=1
                if seen<=offset:
                    if seen%256==0: await asyncio.sleep(0)
                    continue
                count+=1; since_flush+=1
                async def one(): yield row
                try:
                    if n.input_schema: validate_schema(row,n.input_schema)
                    for attempt in range(n.record_retries+1):
                        try:
                            results=[v async for v in transform(ctx,one(),n.config,n.kind)]; break
                        except TransientError:
                            if attempt==n.record_retries: raise
                            ctx.retry(); await asyncio.sleep(min(2**attempt,8))
                    for v in results:
                        if n.output_schema: validate_schema(v,n.output_schema)
                    buffered.extend(results); buffer_bytes+=sum(len(canonical(v).encode())+1 for v in results)
                except (BudgetError,Denied): raise
                except (PipelineError,ValueError,TypeError,OverflowError) as exc:
                    if n.record_errors!='quarantine': raise
                    failures.append((count-1,row,type(exc).__name__)); buffer_bytes+=len(canonical(row).encode())
                if since_flush>=n.batch_size or buffer_bytes>=min(p.limits.max_bytes,4*1024**2): await flush()
        if seen<offset: raise PipelineError('Checkpoint exceeds input')
        if since_flush: await flush()
        async def combine():
            for part in parts:
                for i,row in enumerate(self.store.records(part)):
                    if i%256==0: await asyncio.sleep(0)
                    yield row
        return await self.store.put(combine(),p.limits)
    async def _records(self,ctx,n,sources,p):
        async def upstream():
            for a in sources:
                for i,row in enumerate(self.store.records(a)):
                    if i%256==0: await asyncio.sleep(0)
                    if n.input_schema: validate_schema(row,n.input_schema)
                    if n.kind in self.custom and self.custom[n.kind].input_schema: validate_schema(row,self.custom[n.kind].input_schema)
                    yield row
        if n.kind=='input': stream=ingest(ctx,n.config)
        elif n.kind=='output': stream=export(ctx,upstream(),n.config,sources=sources if n.input_schema is None else None)
        elif n.kind=='bundle':
            async def bundle():
                result=[]; size=0
                for source in sources:
                    for offset,row in enumerate(self.store.records(source)):
                        if n.input_schema: validate_schema(row,n.input_schema)
                        item={'source':source.digest,'offset':offset,'record':row}; size+=len(canonical(item).encode())
                        if len(result)>=n.config.get('max_items',100) or size>min(p.limits.max_bytes,4*1024**2): raise BudgetError('Bundle size limit')
                        result.append(item)
                        if offset%256==0: await asyncio.sleep(0)
                yield {'evidence':result}
            stream=bundle()
        elif n.kind=='join':
            from .processors import join_records
            if len(sources)!=2: raise PipelineError('Join inputs must both complete')
            stream=join_records(ctx,sources,n.config,n.input_schema)
        elif n.kind=='hybrid_retrieve':
            from .retrieval import retrieve
            name=n.config['model']; provider=make_provider(self.models[name],timeout=min(n.timeout,self.models[name].timeout_seconds))
            stream=retrieve(ctx,upstream(),n.config,provider)
        elif n.kind=='agent':
            async def process():
                name=n.config['model']; provider=self.providers.get(name) or make_provider(self.models[name],timeout=min(n.timeout,self.models[name].timeout_seconds))
                async for row in upstream(): yield await agent(row,n.config,provider,ctx)
            stream=process()
        elif n.kind in self.custom: stream=self.custom[n.kind].execute(ctx,upstream(),n.config)
        else: stream=transform(ctx,upstream(),n.config,n.kind)
        try:
            async for row in stream:
                if n.output_schema: validate_schema(row,n.output_schema)
                if n.kind in self.custom and self.custom[n.kind].output_schema: validate_schema(row,self.custom[n.kind].output_schema)
                yield row
        finally: await stream.aclose()
    def inspect(self,rid):
        result=self.store.run(rid); result['snapshot']=json.loads(result['snapshot']); result['nodes']=list(self.store.node_rows(rid).values()); result['counters']=self.store.counters(rid); return result
    def runs(self): return self.store.run_rows()
    def artifacts(self): return self.store.artifact_rows()
BUILTINS={'input','output','normalise','merge','approval','identity','select','deduplicate','rename','filter','validate','agent','bundle','hybrid_retrieve','join'}|EXTRA_PROCESSORS

BATCHABLE={"normalise","identity","select","rename","filter","validate","cast","fill_missing","hash","replace_text","flatten"}
