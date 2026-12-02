"""Persistent local triggers. Claims are committed before execution; uncertain work is never replayed automatically."""
from __future__ import annotations
import asyncio, fnmatch, hashlib, time, uuid
from .validation_primitives import utc_clock
from datetime import datetime, timezone, timedelta
from pathlib import Path
from .contracts import Pipeline, PipelineError, ConfigError, canonical, parse_json, ident, integer
from .security import safe_path
from .processors import FORMATS
from .storage import Store
from .engine import Engine

def next_due(trigger, now):
    """Calendar schedules use UTC, avoiding ambiguous DST transitions."""
    if trigger['mode']=='interval': return now+trigger['seconds']
    current=datetime.fromtimestamp(now,timezone.utc)
    hour,minute=map(int,trigger['at'].split(':'))
    for offset in range(8):
        candidate=(current+timedelta(days=offset)).replace(hour=hour,minute=minute,second=0,microsecond=0)
        if candidate>current and (trigger['mode']=='daily' or candidate.weekday() in trigger['days']): return candidate.timestamp()
    raise ConfigError('No future schedule occurrence')

class Automations:
    def __init__(self,root):
        self.root=Path(root).resolve(); self.store=Store(self.root,journal_only=True); self.db=self.store.db
        self.db.executescript('''CREATE TABLE IF NOT EXISTS automations(id TEXT PRIMARY KEY, definition TEXT NOT NULL, trigger TEXT NOT NULL, enabled INTEGER NOT NULL, due REAL NOT NULL, last_status TEXT);
        CREATE TABLE IF NOT EXISTS automation_files(job TEXT,path TEXT, signature TEXT, seen INTEGER NOT NULL, PRIMARY KEY(job,path));
        CREATE TABLE IF NOT EXISTS automation_attempts(id TEXT PRIMARY KEY, job TEXT, source TEXT, started REAL, status TEXT, run TEXT);''')
    def close(self): self.store.close()
    def list(self): return [dict(r) for r in self.db.execute('SELECT id,trigger,enabled,due,last_status FROM automations ORDER BY id')]
    def attempts(self): return [dict(r) for r in self.db.execute('SELECT * FROM automation_attempts ORDER BY started DESC LIMIT 200')]
    def _files(self,folder,pattern):
        path=safe_path(self.root,folder)
        if not path.is_dir() or Path(folder).parts[0] in ('output','pipelines'): raise ConfigError('Watch an input folder inside the workspace')
        result={}
        for i,p in enumerate(path.iterdir()):
            if i>=10000: raise ConfigError('Watch folder exceeds entry limit')
            if p.name.startswith('.') or not fnmatch.fnmatchcase(p.name,pattern) or p.suffix[1:].lower() not in FORMATS-{'directory','artifact','inline'}: continue
            try:
                rel=p.relative_to(self.root).as_posix(); q=safe_path(self.root,rel)
                if not q.is_file(): continue
                st=q.stat(); result[rel]=f'{st.st_size}:{st.st_mtime_ns}:{st.st_ino}'
            except (OSError,PipelineError): continue
        return result
    def add(self,name,pipeline,*,mode='interval',minutes=15,folder='',pattern='*',input_id='',now=None,at='09:00',days=None):
        ident(name); now=time.time() if now is None else now
        p=Pipeline.parse(pipeline.snapshot())
        if not p.local_only or any(n.kind=='approval' or (n.kind=='agent' and (n.config.get('tools') or n.config.get('approval_tools'))) for n in p.nodes): raise ConfigError('Automation requires local-only workflows without tools or approvals')
        if mode=='interval':
            integer(minutes,'interval minutes',1,10080); trigger={'mode':mode,'seconds':minutes*60}; baseline={}
        elif mode in ('daily','weekly'):
            if not utc_clock(at): raise ConfigError('Use UTC time HH:MM')
            if mode=='weekly' and (not isinstance(days,list) or not days or any(type(d) is not int or not 0<=d<=6 for d in days)): raise ConfigError('Select weekdays 0–6 (Monday–Sunday)')
            trigger={'mode':mode,'at':at,'days':sorted(set(days)) if mode=='weekly' else []}; baseline={}
        elif mode in ('folder','modified'):
            if not pattern or len(pattern)>128 or '/' in pattern or '\\' in pattern: raise ConfigError('Use a filename pattern')
            inputs=[n for n in p.nodes if n.id==input_id and n.kind=='input']
            if len(inputs)!=1: raise ConfigError('Choose the input node to bind new files to')
            baseline=self._files(folder,pattern); trigger={'mode':mode,'folder':folder,'pattern':pattern,'input':input_id}
        else: raise ConfigError('Unknown trigger')
        # A folder binding can be validated only when an actual file exists. All other checks run at dispatch.
        if mode in ('interval','daily','weekly'):
            from .application import models
            e=Engine(self.root,models(self.root))
            try: e.validate(p)
            finally: e.close()
        if self.db.execute('SELECT 1 FROM automations WHERE id=?',(name,)).fetchone(): raise ConfigError('Automation name already exists')
        with self.db:
            self.db.execute('INSERT INTO automations VALUES(?,?,?,?,?,?)',(name,canonical(p.snapshot()),canonical(trigger),0,next_due(trigger,now) if mode in ('interval','daily','weekly') else now,'configured'))
            self.db.executemany('INSERT INTO automation_files VALUES(?,?,?,1)',[(name,k,v) for k,v in baseline.items()])
    def enable(self,name,value):
        with self.db:
            if self.db.execute('UPDATE automations SET enabled=? WHERE id=?',(int(value),name)).rowcount!=1: raise ConfigError('Unknown automation')
    def delete(self,name):
        with self.db:
            self.db.execute('DELETE FROM automations WHERE id=?',(name,)); self.db.execute('DELETE FROM automation_files WHERE job=?',(name,))
    def _bound(self,raw,trigger,source,attempt):
        for n in raw['nodes']:
            if source and n['id']==trigger['input']: n['config']={'path':source}
            if n['kind']=='output':
                original=Path(n['config']['path']); n['config']['path']=original.with_name(original.stem+'-'+attempt+original.suffix).as_posix()
        return Pipeline.parse(raw)
    def tick(self,now=None,stop=None):
        """Run at most one dispatch per enabled job per poll. A single worker owns a workspace."""
        fixed_now=now
        lock=hashlib.sha256(b'agentic-pipeline-automation-worker').hexdigest()[:32]
        with self.store.ownership(lock):
            with self.db:
                # The dispatch claim survives a crash. Surface it on the job as well
                # as the attempt; never replay an uncertain external operation.
                self.db.execute("UPDATE automations SET last_status='interrupted' WHERE id IN (SELECT job FROM automation_attempts WHERE status='running')")
                self.db.execute("UPDATE automation_attempts SET status='interrupted' WHERE status='running'")
            for job in self.db.execute('SELECT * FROM automations WHERE enabled=1 ORDER BY id').fetchall():
                if stop is not None and stop.is_set(): break
                now=time.time() if fixed_now is None else fixed_now
                name=job['id']; source=None
                try:
                    t=parse_json(job['trigger'])
                    if t['mode'] in ('interval','daily','weekly'):
                        if now<job['due']: continue
                    else:
                        files=self._files(t['folder'],t['pattern']); old={r['path']:r for r in self.db.execute('SELECT * FROM automation_files WHERE job=?',(name,))}
                        with self.db:
                            for path,sig in files.items():
                                prev=old.get(path)
                                if prev is None or (prev['signature']!=sig and (not prev['seen'] or t['mode']=='modified')): self.db.execute('INSERT OR REPLACE INTO automation_files VALUES(?,?,?,0)',(name,path,sig))
                                elif not prev['seen'] and source is None: source=path
                            for path in old.keys()-files.keys(): self.db.execute('DELETE FROM automation_files WHERE job=? AND path=?',(name,path))
                        if source is None: continue
                    attempt=uuid.uuid4().hex
                    with self.db:
                        current=self.db.execute('SELECT enabled,definition,trigger FROM automations WHERE id=?',(name,)).fetchone()
                        if not current or not current[0] or current[1]!=job['definition'] or current[2]!=job['trigger']: continue
                        if source: self.db.execute('UPDATE automation_files SET seen=1 WHERE job=? AND path=?',(name,source))
                        else: self.db.execute('UPDATE automations SET due=? WHERE id=?',(next_due(t,now),name))
                        self.db.execute('INSERT INTO automation_attempts VALUES(?,?,?,?,?,NULL)',(attempt,name,source,now,'running'))
                    from .application import models
                    e=None
                    try:
                        e=Engine(self.root,models(self.root))
                        result=asyncio.run(e.run(self._bound(parse_json(job['definition']),t,source,attempt)))
                        status=result['status']; rid=result['id']
                    except Exception as exc: status='failed: '+type(exc).__name__; rid=None
                    finally:
                        if e: e.close()
                    with self.db: self.db.execute('UPDATE automation_attempts SET status=?,run=? WHERE id=?',(status,rid,attempt))
                except Exception as exc: status='failed: '+type(exc).__name__
                with self.db: self.db.execute('UPDATE automations SET last_status=? WHERE id=?',(status,name))

def worker(root,stop=None,poll=5):
    import threading
    stop=stop or threading.Event(); a=Automations(root)
    try:
        with a.store.ownership(hashlib.sha256(b'agentic-pipeline-automation-service').hexdigest()[:32]):
            while not stop.is_set():
                a.tick(stop=stop); stop.wait(poll)
    finally: a.close()
