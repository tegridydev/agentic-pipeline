"""Shared Studio lifecycle, workspace and execution ownership."""
from __future__ import annotations
import asyncio, threading
from itertools import islice
from pathlib import Path
from ..contracts import Pipeline, PipelineError, ConfigError, ident, parse_json
from ..engine import Engine
from ..security import safe_path
from ..automation import worker
from ..application import models
from ..setup import initialise
from .assets import MAX_BODY
from .router import dispatch

class StudioService:
    def __init__(self,root):
        self.root=Path(root).resolve()
        self.lock=threading.RLock(); self.planner_lock=threading.Lock(); self.active=None; self.thread=None; self.worker_thread=None; self.worker_stop=threading.Event(); self.worker_error=None; self.error=None
        self.closing=threading.Event()
        self.setup_report=initialise(self.root)
        from ..managed_ai import Manager
        self.managed=Manager(self.root)
    def engine(self): return Engine(self.root,models(self.root))
    def _preferences_path(self): return safe_path(self.root/'.pipeline','studio-preferences.json')
    def preferences(self):
        path=self._preferences_path()
        from ..contracts import load_json
        value=load_json(path,limit=4096) if path.exists() else {}
        if not isinstance(value,dict) or set(value)-{'theme','start_managed'} or value.get('theme','Mocha') not in ('Mocha','Macchiato','Frappé','Latte') or type(value.get('start_managed',True)) is not bool: raise ConfigError('Invalid Studio preferences')
        return {'theme':'Mocha','start_managed':True,**value}
    def _draft_path(self): return safe_path(self.root/'.pipeline','studio-draft.json')
    def _draft(self):
        path=self._draft_path()
        if not path.exists(): return {'revision':None,'draft':None}
        from ..contracts import load_json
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
    def request(self, method, path, data):
        return dispatch(self, method, path, data)
