"""Loopback-only Studio transport. Not a remote or multi-tenant HTTP service."""
from __future__ import annotations
import asyncio, hmac, secrets, threading, webbrowser, uuid, os, re, hashlib, time
from itertools import islice
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from .contracts import Pipeline, PipelineError, ConfigError, ident, canonical, parse_json, load_definition
from .engine import Engine, BUILTINS
from .workflows import plan, OBJECTIVES, GraphDraft
from .backends import settings, OPTIONS, atomic_json
from .security import safe_path
from .automation import Automations, worker
from .cli import models
from .editing import save_model
from .setup import initialise, health, discover_local, configure_local, create_json_once
from .storage import Store

ASSETS=Path(__file__).with_name('web')
MAX_BODY=2*1024**2
ASSET_FILES={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),'/graph.js':('graph.js','text/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8'),'/favicon.svg':('favicon.svg','image/svg+xml'),'/favicon.ico':('favicon.svg','image/svg+xml')}

class StudioService:
    def __init__(self,root):
        self.root=Path(root).resolve()
        self.lock=threading.RLock(); self.planner_lock=threading.Lock(); self.active=None; self.thread=None; self.worker_thread=None; self.worker_stop=threading.Event(); self.worker_error=None; self.error=None
        self.closing=threading.Event()
        self.setup_report=initialise(self.root)
        from .managed_ai import Manager
        self.managed=Manager(self.root)
    def engine(self): return Engine(self.root,models(self.root))
    def _preferences_path(self): return safe_path(self.root/'.pipeline','studio-preferences.json')
    def preferences(self):
        path=self._preferences_path()
        from .contracts import load_json
        value=load_json(path,limit=4096) if path.exists() else {}
        if not isinstance(value,dict) or set(value)-{'theme','start_managed'} or value.get('theme','Mocha') not in ('Mocha','Macchiato','Frappé','Latte') or type(value.get('start_managed',True)) is not bool: raise ConfigError('Invalid Studio preferences')
        return {'theme':'Mocha','start_managed':True,**value}
    def _draft_path(self): return safe_path(self.root/'.pipeline','studio-draft.json')
    def _draft(self):
        path=self._draft_path()
        if not path.exists(): return {'revision':None,'draft':None}
        from .contracts import load_json
        return load_json(path,limit=MAX_BODY)
    def _workflow_path(self,name): return safe_path(self.root,'pipelines/'+ident(name)+'.studio.json')
    def _workflows(self):
        return [p.name[:-12] for p in sorted(safe_path(self.root,'pipelines').glob('*.studio.json')) if not p.is_symlink() and p.is_file()][:500]
    def _workflow_files(self):
        """Discover plain CLI definitions without exposing arbitrary workspace files."""
        folder=safe_path(self.root,'pipelines'); result=[]
        for path in islice(folder.iterdir(),1000):
            if path.name.startswith('.') or path.name.endswith('.studio.json') or path.suffix.lower() not in ('.json','.toml'):
                continue
            relative=path.relative_to(self.root).as_posix()
            try:
                checked=safe_path(self.root,relative)
                if checked.is_file() and checked.stat().st_size<=1_000_000: result.append(relative)
            except (PipelineError,OSError): continue
        return sorted(result)[:500]
    def _start(self,p=None,rid=None,approve=False,allow_external=False):
        with self.lock:
            if self.managed.status()['busy']: raise ConfigError('Wait for local AI setup to finish')
            if self.thread and self.thread.is_alive(): raise ConfigError('An interactive run is already active')
            if self.planner_lock.locked(): raise ConfigError('Wait for the active model operation to finish')
            # Validate before starting. Explicitly preserve engine permissions.
            e=self.engine()
            try:
                if p is not None: e.validate(p); definition=p
                else: definition=Pipeline.parse(parse_json(e.store.run(rid)['snapshot']))
                if not definition.local_only and not allow_external: raise ConfigError('Confirm external-capable execution before starting')
            finally: e.close()
            self.active=rid; self.error=None
            def run():
                e=None
                try:
                    def event(r,n,s): self.active=r
                    e=self.engine(); e.on_event=event
                    result=asyncio.run(e.run(p) if p is not None else e.resume(rid,approved=approve)); self.active=result['id']
                except Exception as exc: self.error=type(exc).__name__+': execution failed; inspect history'
                finally:
                    if e: e.close()
            self.thread=threading.Thread(target=run,daemon=True); self.thread.start()
        return {'accepted':True}
    def _worker(self):
        with self.lock:
            if self.managed.status()['busy']: raise ConfigError('Wait for local AI setup to finish')
            if self.worker_thread and self.worker_thread.is_alive(): return
            if self.planner_lock.locked(): raise ConfigError('Wait for the active model operation to finish')
            self.worker_stop.clear(); self.worker_error=None
            def run():
                try: worker(self.root,self.worker_stop)
                except Exception as exc: self.worker_error=type(exc).__name__
            self.worker_thread=threading.Thread(target=run,daemon=True); self.worker_thread.start()
    def status(self):
        return {'active':self.active,'busy':bool(self.thread and self.thread.is_alive()),'error':self.error,'worker':bool(self.worker_thread and self.worker_thread.is_alive()),'worker_error':self.worker_error}
    def request(self,method,path,data):
        if self.closing.is_set(): raise ConfigError('Studio is closing; reopen it to continue')
        if method=='GET':
            if path=='/nodes':
                configured=models(self.root)
                return {'kinds':sorted(BUILTINS),'objectives':list(OBJECTIVES),'models':['tiny-classifier',*sorted(k for k,v in configured.items() if not v.get('embeddings'))],'embedding_models':sorted(k for k,v in configured.items() if v.get('embeddings') and not v.get('external'))}
            if path=='/status': return self.status()
            if path=='/health': return self.setup_report
            if path=='/health/check': return health(self.root)
            if path=='/preferences': return self.preferences()
            if path=='/draft':
                with self.lock: return self._draft()
            if path=='/workflows': return self._workflows()
            if path=='/workflow-files': return self._workflow_files()
            if path.startswith('/workflows/'):
                p=self._workflow_path(path.split('/')[-1]); return parse_json(p.read_text()) if p.stat().st_size<=MAX_BODY else None
            if path=='/storage': return {'settings':settings(self.root),'options':OPTIONS,'execution':'sqlite','artifacts':'filesystem'}
            if path=='/managed-ai/status': return self.managed.status()
            if path=='/local-ai':
                from .local_ai import model_catalogue
                return model_catalogue(self.root)
            if path=='/models': return {'names':['tiny-classifier',*sorted(models(self.root))]}
        if method=='POST':
            if path.startswith('/managed-ai/'):
                with self.lock:
                    if self.status()['busy'] or self.status()['worker'] or self.planner_lock.locked(): raise ConfigError('Stop active workflows and model probes before managing local AI')
                    if path=='/managed-ai/plan':
                        if data.get('online_ack') is not True: raise ConfigError('Approve online model metadata lookup')
                        return self.managed.plan(data['tag'])
                    if path=='/managed-ai/install': return self.managed.start(plan_id=data['plan_id'],approved=data.get('approved') is True)
                    if path=='/managed-ai/restart': return self.managed.start(restart=True)
                    if path=='/managed-ai/stop': return self.managed.stop()
                    raise ConfigError('Unknown managed AI operation')
            if self.managed.status()['busy'] and (path.startswith(('/local-ai/','/models')) or path=='/generate'):
                raise ConfigError('Wait for local AI setup to finish')
            if path=='/local-ai/probe':
                from .local_ai import probe_runtime
                return asyncio.run(probe_runtime(data['runtime'],data.get('url'),data.get('key_env','')))
            if path=='/local-ai/llama-health':
                from .local_ai import llama_health
                return asyncio.run(llama_health(data['url'],data.get('key_env','')))
            if path=='/local-ai/connect':
                from .local_ai import local_config,capability_probe
                from dataclasses import asdict
                with self.lock:
                    if self.managed.status()['busy'] or self.status()['busy'] or self.status()['worker'] or self.planner_lock.locked(): raise ConfigError('Stop active workflows and setup before changing models')
                    if data.get('offline_ack') is not True: raise ConfigError('Confirm that the local inference server is trusted and configured for offline operation')
                    config=local_config(data['runtime'],data['model'],**data.get('options',{}))
                    # Do not allow a discovered provider to silently replace a connection.
                    save_model(self.root,data['name'],asdict(config),replace=data.get('replace') is True)
                return {'saved':True}
            if path=='/local-ai/test':
                from .local_ai import capability_probe
                from .providers import Model
                name=ident(data['name']); raw=models(self.root).get(name)
                if raw is None: raise ConfigError('Select a configured language or embedding model')
                with self.lock:
                    if self.managed.status()['busy'] or self.status()['busy'] or self.status()['worker']: raise ConfigError('Stop active workflows and setup before probing a model')
                    if not self.planner_lock.acquire(blocking=False): raise ConfigError('Another model probe is active')
                try: return asyncio.run(capability_probe(Model.parse(raw),data.get('mode','json')))
                finally: self.planner_lock.release()
            if path=='/local-ai/lm-inventory':
                from .local_ai import LMStudioManagement
                return asyncio.run(LMStudioManagement(data['url'],data.get('key_env',''),timeout=3).inventory())
            if path=='/local-ai/lm-load':
                from .local_ai import LMStudioManagement
                with self.lock:
                    if self.managed.status()['busy'] or self.status()['busy'] or self.status()['worker'] or self.planner_lock.locked(): raise ConfigError('Stop active workflows and setup before loading models')
                    if data.get('approved') is not True: raise ConfigError('Explicit load approval required')
                    return asyncio.run(LMStudioManagement(data['url'],data.get('key_env','')).load(data['model'],data.get('context',8192)))
            if path=='/models/discover-local': return asyncio.run(discover_local())
            if path=='/models/configure-local':
                with self.lock:
                    if self.managed.status()['busy'] or self.status()['busy'] or self.status()['worker']: raise ConfigError('Stop runs, setup and worker before changing models')
                    return configure_local(self.root,data['service'],data['model'],data['name'])
            if path=='/plan':
                p=plan(data['source'],data['objective'],data['destination'],model=data.get('model','tiny-classifier'),instruction=data.get('instruction',''),scope=data.get('scope','Each record'),name=data.get('name','workflow'))
                e=self.engine()
                try: e.validate(p)
                finally: e.close()
                return {'pipeline':p.snapshot(),'positions':GraphDraft(p).layout()}
            if path=='/generate':
                from .planner import generate
                from .providers import make_provider, Model
                name=ident(data['model']); raw=models(self.root).get(name)
                if raw is None: raise ConfigError('Configure a local instruction-following model before generating workflows')
                model=Model.parse(raw)
                if model.external: raise ConfigError('AI drafting is local-only')
                with self.lock:
                    if self.managed.status()['busy'] or self.status()['busy'] or self.status()['worker']: raise ConfigError('Stop active workflows and setup before drafting')
                    if not self.planner_lock.acquire(blocking=False): raise ConfigError('A workflow draft is already being generated')
                try: p=asyncio.run(generate(make_provider(model),data))
                finally: self.planner_lock.release()
                e=self.engine()
                try: e.validate(p)
                finally: e.close()
                return {'pipeline':p.snapshot(),'positions':GraphDraft(p).layout()}
            if path=='/workflow-files/open':
                relative=data['path']
                if not isinstance(relative,str) or not relative.startswith('pipelines/') or Path(relative).suffix.lower() not in ('.json','.toml') or relative.endswith('.studio.json'):
                    raise ConfigError('Choose a JSON or TOML workflow under pipelines/')
                p=load_definition(safe_path(self.root,relative)); e=self.engine()
                try: e.validate(p)
                finally: e.close()
                return {'pipeline':p.snapshot(),'positions':GraphDraft(p).layout()}
            if path=='/definitions/import':
                p=Pipeline.parse(data['pipeline']); e=self.engine()
                try: e.validate(p)
                finally: e.close()
                return {'pipeline':p.snapshot(),'positions':GraphDraft(p).layout()}
            if path=='/preferences':
                if set(data)!={'theme','start_managed'} or data['theme'] not in ('Mocha','Macchiato','Frappé','Latte') or type(data['start_managed']) is not bool: raise ConfigError('Invalid Studio preferences')
                with self.lock: atomic_json(self._preferences_path(),data)
                return self.preferences()
            if path=='/draft':
                # A draft can be incomplete but must be a bounded, well-formed definition.
                raw=data['draft']; definition=raw['pipeline']
                if not isinstance(definition,dict): raise ConfigError('Invalid draft definition')
                empty=definition.get('nodes')==[]
                p=Pipeline.parse({**definition,'nodes':[{'id':'placeholder','kind':'input','config':{'format':'inline','records':[]}}]} if empty else definition); positions=raw.get('positions',{}); ids=set() if empty else {n.id for n in p.nodes}
                snapshot=p.snapshot()
                if empty: snapshot['nodes']=[]
                if (not empty and len(ids)!=len(p.nodes)) or not isinstance(positions,dict) or len(positions)>256 or any(k not in ids or not isinstance(v,list) or len(v)!=2 or any(type(x) not in (int,float) or not -100000<=x<=100000 for x in v) for k,v in positions.items()): raise ConfigError('Invalid draft node positions')
                with self.lock:
                    store=Store(self.root,journal_only=True)
                    try:
                        with store.ownership(hashlib.md5(b'studio-draft',usedforsecurity=False).hexdigest()):
                            current=self._draft()
                            if data.get('revision')!=current['revision']: raise ConfigError('Draft changed in another session; export your edits and reopen Studio before saving')
                            payload={'revision':uuid.uuid4().hex,'draft':{'pipeline':snapshot,'positions':positions}}
                            if len(canonical(payload).encode())>MAX_BODY: raise ConfigError('Draft too large')
                            atomic_json(self._draft_path(),payload)
                    finally: store.close()
                return {'revision':payload['revision']}
            if path=='/workflows':
                p=Pipeline.parse(data['pipeline']); name=ident(data['name']); positions=data.get('positions',{}); node_ids={n.id for n in p.nodes}
                if not isinstance(positions,dict) or len(positions)>256 or any(k not in node_ids or not isinstance(v,list) or len(v)!=2 or any(type(x) not in (int,float) or not -100000<=x<=100000 for x in v) for k,v in positions.items()): raise ConfigError('Invalid node positions')
                with self.lock:
                    path=self._workflow_path(name); payload={'pipeline':p.snapshot(),'positions':positions}
                    if data.get('replace') is True: atomic_json(path,payload)
                    elif not create_json_once(path,payload): raise ConfigError('Workflow already exists; confirm replacement')
                return {'saved':True}
            if path=='/run':
                p=Pipeline.parse(data['pipeline']); renamed={}
                if data.get('fresh_outputs') is True:
                    raw=p.snapshot()
                    for node in raw['nodes']:
                        if node['kind']!='output': continue
                        old=node['config'].get('path'); target=safe_path(self.root,old,write=True)
                        if target.exists():
                            if old not in renamed:
                                relative=Path(old); renamed[old]=relative.with_name(relative.stem+'-'+uuid.uuid4().hex[:12]+relative.suffix).as_posix()
                            node['config']['path']=renamed[old]
                    p=Pipeline.parse(raw)
                return {**self._start(p,allow_external=data.get('allow_external') is True),'renamed':renamed}
            if path=='/resume': return self._start(rid=data['id'],approve=data.get('approve') is True,allow_external=data.get('allow_external') is True)
            if path=='/worker':
                if data.get('enabled') is True: self._worker()
                else: self.worker_stop.set()
                return self.status()
            if path=='/storage':
                with self.lock:
                    if self.status()['busy'] or self.status()['worker']: raise ConfigError('Stop runs and automation worker before changing storage')
                    if set(data)!=OPTIONS.keys() or any(v not in OPTIONS[k] for k,v in data.items()) or (data['retrieval']=='fts5' and data['memory']!='sqlite'): raise ConfigError('Invalid storage settings')
                    if data['retrieval']=='fts5':
                        import sqlite3
                        from contextlib import closing
                        with closing(sqlite3.connect(':memory:')) as db: db.execute('CREATE VIRTUAL TABLE probe USING fts5(value)')
                    # Explicit connection test before enabling optional services.
                    if data['memory']=='postgresql' or data['cache'] in ('redis','valkey'):
                        from .database_adapters import PostgresMemory,RedisCache
                        # Adapter constructors only need the workspace identity for the probe.
                        from types import SimpleNamespace
                        store=SimpleNamespace(root=self.root)
                        if data['memory']=='postgresql': PostgresMemory(store).test()
                        if data['cache'] in ('redis','valkey'):
                            cache=RedisCache(store)
                            try: cache.test()
                            finally: cache.close()
                    atomic_json(safe_path(self.root,'storage.json'),data)
                return {'saved':True,'note':'Existing backend data is retained, not migrated.'}
            if path=='/models':
                with self.lock:
                    if self.managed.status()['busy'] or self.status()['busy'] or self.status()['worker']: raise ConfigError('Stop runs, setup and worker before changing models')
                    save_model(self.root,data['name'],data['config'],replace=data.get('replace') is True)
                return {'saved':True}
            if path=='/import':
                import base64
                from .processors import FORMATS
                filename=data['name']
                if not isinstance(filename,str) or not filename or len(filename)>255 or Path(filename).name!=filename or filename.startswith('.'): raise ConfigError('Invalid import filename')
                safe_path(self.root,filename)  # apply sensitive-name and reserved-path policy before renaming
                suffix=Path(filename).suffix.lower()
                if suffix[1:] not in FORMATS-{'directory','artifact','inline'}: raise ConfigError('Unsupported input format')
                payload=base64.b64decode(data['content'],validate=True)
                if len(payload)>1024**2: raise ConfigError('Browser imports limited to 1 MiB; use workspace paths for larger files')
                folder=safe_path(self.root,'input/imported'); folder.mkdir(exist_ok=True)
                relative='input/imported/'+uuid.uuid4().hex+suffix
                target=safe_path(self.root,relative)
                fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_BINARY',0),0o600)
                try:
                    with os.fdopen(fd,'wb') as out: out.write(payload)
                except BaseException:
                    target.unlink(missing_ok=True); raise
                return {'path':relative}
        if path.startswith('/automations'):
            a=Automations(self.root)
            try:
                if method=='GET':
                    if path=='/automations/attempts': return a.attempts()
                    if path=='/automations': return a.list()
                    raise ConfigError('Unknown automation operation')
                if path=='/automations': a.add(data['name'],Pipeline.parse(data['pipeline']),mode=data.get('mode','interval'),minutes=data.get('minutes',15),folder=data.get('folder','input'),pattern=data.get('pattern','*'),input_id=data.get('input_id','input'),at=data.get('at','09:00'),days=data.get('days'))
                elif path=='/automations/enable': a.enable(data['name'],data['enabled'] is True)
                elif path=='/automations/delete': a.delete(data['name'])
                else: raise ConfigError('Unknown automation operation')
                return {'saved':True}
            finally: a.close()
        if (method=='GET' and (path in ('/runs','/artifacts') or path.startswith(('/runs/','/artifacts/')))) or (method=='POST' and path in ('/storage/backup','/control')):
            store=Store(self.root,journal_only=True)
            try:
                if path=='/runs': return store.run_rows(200)
                if path.startswith('/runs/'):
                    parts=path.split('/')
                    rid=parts[2]; r=store.run(rid)
                    if len(parts)==4 and parts[3]=='status':
                        return {'id':rid,'pipeline':r['pipeline'],'status':r['status'],'nodes':store.node_statuses(rid)}
                    if len(parts)!=3: raise ConfigError('Unknown run operation')
                    r['snapshot']=parse_json(r['snapshot']); r['nodes']=list(store.node_rows(rid).values()); r['counters']=store.counters(rid); return r
                if path=='/artifacts': return store.artifact_rows(200)
                if path.startswith('/artifacts/'):
                    a=store.descriptor(path.split('/')[-1],verify=False)
                    with store.open_blob(a) as f:
                        store.verify(a,f)
                        raw=f.read(65536)
                    return {'preview':raw.decode('utf-8',errors='replace'),'truncated':a.size>len(raw),'artifact':a.dict()}
                if path=='/storage/backup': return store.backup_journal(data['path'])
                if path=='/control':
                    if data['action'] not in ('pause','cancel'): raise ConfigError('Invalid control')
                    return {'action':store.control(data['id'],data['action'])}
            finally: store.close()
        e=self.engine()
        try:
            if method=='POST':
                if path=='/validate': return {'order':e.validate(Pipeline.parse(data['pipeline']))}
                if path=='/memory/list': return e.store.memory_list(ident(data['scope']),data.get('query',''))
                if path=='/memory/search': return e.store.memory_search(ident(data['scope']),data.get('query',''))
                if path=='/memory/set': e.store.memory_set(ident(data['scope']),ident(data['key']),data['value']); return {'saved':True}
                if path=='/memory/delete': return {'deleted':e.store.memory_delete(ident(data['scope']),ident(data['key']))}
                if path=='/models/test':
                    from .providers import make_provider
                    name=ident(data['name']); provider=e.providers.get(name) or make_provider(e.models[name]); return asyncio.run(provider.discover())
            raise ConfigError('Unknown API operation')
        finally: e.close()

class StudioServer(ThreadingHTTPServer):
    # Drain accepted HTTP requests on normal shutdown before disposing services.
    daemon_threads=False
    def __init__(self,root,port=0):
        self.service=StudioService(root); self.token=secrets.token_urlsafe(32); self.slots=threading.BoundedSemaphore(16)
        super().__init__(('127.0.0.1',port),Handler)
        self.origin=f'http://127.0.0.1:{self.server_port}'
        self.assets={path:((ASSETS/name).read_bytes(),ctype) for path,(name,ctype) in ASSET_FILES.items()}
    def process_request(self,request,address):
        if not self.slots.acquire(blocking=False): self.shutdown_request(request); return
        try: super().process_request(request,address)
        except BaseException: self.slots.release(); raise
    def process_request_thread(self,*args):
        try: super().process_request_thread(*args)
        finally: self.slots.release()
    def server_close(self):
        self.service.closing.set()
        self.service.worker_stop.set()
        try:
            super().server_close()
            # The worker stops claiming new attempts, but an existing job is
            # allowed to finish. Keep its inference runtime available until then.
            for thread in (self.service.thread,self.service.worker_thread):
                if thread and thread.is_alive():
                    print('Closing Studio: waiting for active work to finish ...',flush=True)
                    thread.join()
        finally:
            self.service.managed.close()

class Handler(BaseHTTPRequestHandler):
    server:StudioServer
    server_version='PipelineStudio'
    sys_version=''
    def version_string(self): return self.server_version
    def setup(self): super().setup(); self.connection.settimeout(10)
    def log_message(self,*args): pass  # no tokens or input payloads in logs
    def parse_request(self):
        ok=super().parse_request()
        if ok and (self.request_version not in ('HTTP/1.0','HTTP/1.1') or self.requestline.split()[1].startswith('//')):
            self.json(400,{'error':'Invalid request target'}); return False
        return ok
    def send(self,status,body,ctype='application/json; charset=utf-8'):
        self.close_connection=True
        self.send_response(status); self.send_header('Connection','close'); self.send_header('Cross-Origin-Resource-Policy','same-origin'); self.send_header('X-DNS-Prefetch-Control','off'); self.send_header('Permissions-Policy','camera=(), microphone=(), geolocation=()'); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('X-Frame-Options','DENY')
        self.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers(); self.wfile.write(body)
    def json(self,status,obj): self.send(status,canonical(obj).encode())
    def send_error(self,code,message=None,explain=None):
        # Base handler errors must not reflect attacker-controlled request text.
        self.json(code,{'error':'Invalid or unsupported HTTP request'})
    def read_body(self,size):
        # read1 returns after at most one underlying read, so a slow sender cannot
        # keep a request slot indefinitely by trickling bytes below socket timeout.
        deadline=time.monotonic()+10
        body=bytearray()
        while len(body)<size:
            remaining=deadline-time.monotonic()
            if remaining<=0: raise TimeoutError('Request body deadline')
            self.connection.settimeout(remaining)
            chunk=self.rfile.read1(min(size-len(body),65536))
            if not chunk: break
            body.extend(chunk)
        self.connection.settimeout(10)
        return bytes(body)
    def handle_request(self):
        try:
            if self.headers.defects or any(not re.fullmatch(r'[!#$%&\'*+.^_`|~0-9A-Za-z-]+',k) or any((ord(c)<32 and c!='\t') or ord(c)==127 for c in v) for k,v in self.headers.raw_items()): return self.json(400,{'error':'Invalid request headers'})
            if self.headers.get_all('Host')!=[self.server.origin.removeprefix('http://')]: return self.json(403,{'error':'Host rejected'})
            if not self.path.startswith('/') or self.path.startswith('//') or any(ord(c)<32 for c in self.path): return self.json(400,{'error':'Invalid request target'})
            if self.headers.get_all('Transfer-Encoding') is not None or self.headers.get_all('Expect') is not None: return self.json(400,{'error':'Unsupported request framing'})
            fetch_sites=self.headers.get_all('Sec-Fetch-Site') or []
            if fetch_sites not in ([],['same-origin'],['none']): return self.json(403,{'error':'Cross-site request rejected'})
            path=urlsplit(self.path).path
            if not path.startswith('/api/v1/'):
                if self.command!='GET' or path not in self.server.assets: return self.json(404,{'error':'Not found'})
                body,ctype=self.server.assets[path]; return self.send(200,body,ctype)
            auth=self.headers.get_all('Authorization') or []
            if len(auth)!=1 or not auth[0].isascii() or not hmac.compare_digest(auth[0],'Bearer '+self.server.token): return self.json(401,{'error':'Invalid session'})
            origins=self.headers.get_all('Origin') or []
            if origins not in ([],[self.server.origin]) or (self.command=='POST' and origins!=[self.server.origin]): return self.json(403,{'error':'Origin rejected'})
            data={}
            if self.command=='GET' and self.headers.get_all('Content-Length') not in (None,['0']): return self.json(400,{'error':'GET body prohibited'})
            if self.command=='POST':
                if len(self.headers.get_all('Content-Length') or [])!=1 or len(self.headers.get_all('Content-Type') or [])!=1 or self.headers.get_content_type()!='application/json' or not re.fullmatch(r'[0-9]{1,10}',self.headers['Content-Length']): return self.json(400,{'error':'JSON body required'})
                size=int(self.headers['Content-Length']);
                if not 0<=size<=MAX_BODY: return self.json(413,{'error':'Request too large'})
                raw=self.read_body(size)
                if len(raw)!=size: return self.json(400,{'error':'Incomplete request body'})
                data=parse_json(raw.decode('utf-8'))
                if not isinstance(data,dict): raise ConfigError('Object required')
            self.json(200,self.server.service.request(self.command,path[7:],data))
        except (PipelineError,ValueError,KeyError,TypeError,FileNotFoundError,RecursionError) as exc:
            self.json(400,{'error':str(exc)[:240] if isinstance(exc,PipelineError) else 'Invalid request or missing resource'})
        except (BrokenPipeError,ConnectionResetError,TimeoutError): self.close_connection=True
        except Exception: self.json(500,{'error':'Local operation failed; inspect workspace and logs'})
    do_GET=handle_request
    do_POST=handle_request

def launch(root,port=0,open_browser=True):
    with StudioServer(root,port) as server:
        url=server.origin+'/#session='+server.token
        try: start_managed=server.service.preferences()['start_managed']
        except (PipelineError,OSError,ValueError): start_managed=False; print('Invalid Studio preferences; automatic local AI startup disabled.',flush=True)
        if start_managed and server.service.managed.status()['installed']:
            try: server.service.managed.start(restart=True)
            except (PipelineError,OSError,ValueError) as exc:
                print('Installed local AI could not restart; use Connections to repair or restart.',flush=True)
        print('Workspace ready · Python '+server.service.setup_report['python']+' · SQLite '+server.service.setup_report['sqlite'],flush=True)
        for item in server.service.setup_report['checks']:
            if item['status'] in ('optional','warning'): print(('Security warning: ' if item['status']=='warning' else 'Optional: ')+item['name']+' — '+item['detail'],flush=True)
        print('Local Studio: '+url,flush=True)
        if open_browser:
            try: opened=webbrowser.open(url)
            except (OSError,webbrowser.Error): opened=False
            if not opened: print('Open the Local Studio URL above in your browser.',flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
    return 0
