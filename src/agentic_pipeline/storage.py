"""SQLite execution journal and immutable, content-addressed JSONL artifacts."""
from __future__ import annotations
from .validation_primitives import word_tokens
from dataclasses import dataclass, asdict
from pathlib import Path
import sqlite3, hashlib, tempfile, os, time, uuid, stat
from contextlib import contextmanager
from .contracts import canonical, parse_json, BudgetError, PipelineError
from .security import private_directory, defensive_sqlite
from .validation_primitives import hex_digest

JOURNAL_SCHEMA = 2

@dataclass(frozen=True)
class Artifact:
    digest: str
    records: int
    size: int
    def dict(self): return asdict(self)

class Store:
    def __init__(self, root: Path, *, journal_only: bool = False):
        self.root=root.resolve(); self.home=self.root/'.pipeline'
        if self.home.is_symlink() or getattr(self.home,'is_junction',lambda:False)(): raise PipelineError('State directory is a symlink')
        private_directory(self.home)
        self.blobs=self.home/'blobs'
        if self.blobs.is_symlink() or getattr(self.blobs,'is_junction',lambda:False)(): raise PipelineError('Blob directory is a symlink')
        private_directory(self.blobs)
        db=self.home/'runs.sqlite'
        for path in (db,db.with_name(db.name+'-wal'),db.with_name(db.name+'-shm'),db.with_name(db.name+'-journal')):
            if path.is_symlink() or getattr(path,'is_junction',lambda:False)() or (path.exists() and (not path.is_file() or path.stat().st_nlink>1)): raise PipelineError('Unsafe database file')
            if path.exists() and os.name=='posix':
                if path.stat().st_uid!=os.geteuid(): raise PipelineError('Database file has unexpected owner')
                os.chmod(path,0o600)
        self.db=sqlite3.connect(db,timeout=10)
        try: defensive_sqlite(self.db)
        except BaseException: self.db.close(); raise
        if os.name!='nt': os.chmod(db,0o600)
        self.db.row_factory=sqlite3.Row
        try:
            self.db.execute('PRAGMA foreign_keys=ON')
            self._initialise_schema()
        except BaseException:
            self.db.close(); raise
        self.memory_backend=self.cache_backend=None
        if journal_only: return
        from .backends import settings, LocalMemory, RamCache
        try:
            self.settings=settings(self.root)
            self.memory_backend=LocalMemory(self,self.settings['memory']) if self.settings['memory']!='sqlite' else None
            self.cache_backend=RamCache(self,self.settings['cache']) if self.settings['cache']!='sqlite' else None
            if self.settings['memory']=='postgresql':
                from .database_adapters import PostgresMemory
                self.memory_backend=PostgresMemory(self)
            if self.settings['cache'] in ('redis','valkey'):
                from .database_adapters import RedisCache
                self.cache_backend=RedisCache(self)
            if self.settings['retrieval']=='fts5': self._init_fts()
        except Exception:
            self.db.close(); raise
    def _initialise_schema(self):
        # Read-only hot path; concurrent initialisers recheck under a write lock.
        version=self.db.execute('PRAGMA user_version').fetchone()[0]
        if version==JOURNAL_SCHEMA:
            if self.db.execute('PRAGMA journal_mode').fetchone()[0]!='wal': self.db.execute('PRAGMA journal_mode=WAL')
            return
        if version!=0: raise PipelineError('Unsupported journal schema version; use a fresh workspace')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            version=self.db.execute('PRAGMA user_version').fetchone()[0]
            if version==JOURNAL_SCHEMA:
                self.db.commit(); return
            if version!=0: raise PipelineError('Unsupported journal schema version; use a fresh workspace')
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE name NOT GLOB 'sqlite_*' LIMIT 1").fetchone():
                raise PipelineError('Unversioned journal is not empty; use a fresh workspace')
            schema='''
        CREATE TABLE runs(id TEXT PRIMARY KEY, pipeline TEXT, snapshot TEXT, status TEXT, started REAL, ended REAL, model_calls INTEGER DEFAULT 0, tool_calls INTEGER DEFAULT 0);
        CREATE TABLE nodes(run TEXT, id TEXT, status TEXT, artifact TEXT, error TEXT, attempts INTEGER DEFAULT 0, sources TEXT DEFAULT '[]', PRIMARY KEY(run,id));
        CREATE TABLE events(seq INTEGER PRIMARY KEY, run TEXT, node TEXT, event TEXT, at REAL, detail TEXT);
        CREATE TABLE metadata(run TEXT,key TEXT,value TEXT,PRIMARY KEY(run,key));
        CREATE TABLE cache(key TEXT PRIMARY KEY,artifact TEXT,created REAL);
        CREATE TABLE controls(run TEXT PRIMARY KEY, action TEXT NOT NULL);
        CREATE TABLE counters(run TEXT, name TEXT, value INTEGER NOT NULL, PRIMARY KEY(run,name));
        CREATE TABLE batches(run TEXT,node TEXT,ordinal INTEGER,offset INTEGER,artifact TEXT,PRIMARY KEY(run,node,ordinal));
        CREATE TABLE dead_letters(run TEXT,node TEXT,offset INTEGER,record TEXT,error TEXT,PRIMARY KEY(run,node,offset));
        CREATE TABLE memory(scope TEXT,key TEXT,value TEXT,created REAL,PRIMARY KEY(scope,key));
        CREATE TABLE embedding_cache(key TEXT PRIMARY KEY,vector BLOB NOT NULL CHECK(typeof(vector)='blob'),bytes INTEGER NOT NULL,created REAL NOT NULL);
        CREATE INDEX embedding_cache_created ON embedding_cache(created);
        CREATE INDEX events_run_seq ON events(run,seq);
        CREATE INDEX runs_started ON runs(started DESC);
        CREATE INDEX nodes_artifact_digest ON nodes(json_extract(artifact,'$.digest')) WHERE artifact IS NOT NULL;
        CREATE INDEX events_run_kind ON events(run,event,seq);
            '''
            for statement in schema.split(';'):
                if statement.strip(): self.db.execute(statement)
            self.db.execute(f'PRAGMA user_version={JOURNAL_SCHEMA}')
            self.db.commit()
        except BaseException:
            self.db.rollback(); raise
    def meta(self,rid,key,value=None):
        if value is not None:
            with self.db: self.db.execute('INSERT OR REPLACE INTO metadata VALUES(?,?,?)',(rid,key,canonical(value)))
            return value
        row=self.db.execute('SELECT value FROM metadata WHERE run=? AND key=?',(rid,key)).fetchone()
        return parse_json(row[0]) if row else None
    def cache_get(self,key):
        if self.cache_backend is not None: return self.cache_backend.get(key)
        row=self.db.execute('SELECT artifact FROM cache WHERE key=?',(key,)).fetchone()
        if not row: return None
        try:
            a=Artifact(**parse_json(row[0])); self.verify(a); return a
        except (OSError,PipelineError,ValueError,TypeError):
            with self.db: self.db.execute('DELETE FROM cache WHERE key=?',(key,))
            return None
    def cache_put(self,key,a):
        if self.cache_backend is not None: return self.cache_backend.put(key,a)
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO cache VALUES(?,?,?)',(key,canonical(a.dict()),time.time()))
            if self.db.execute('SELECT count(*) FROM cache').fetchone()[0]>1000:
                self.db.execute('DELETE FROM cache WHERE key IN (SELECT key FROM cache ORDER BY created DESC LIMIT -1 OFFSET 1000)')
    def cache_prune(self,*,max_age_seconds=None,max_bytes=None):
        if self.cache_backend is not None: return self.cache_backend.prune(max_age_seconds,max_bytes)
        from .contracts import integer
        if max_age_seconds is not None: integer(max_age_seconds,'cache age',0,10**10)
        if max_bytes is not None: integer(max_bytes,'cache bytes',0,2**40)
        removed=0; used=0; now=time.time()
        with self.db:
            for row in self.db.execute('SELECT key,artifact,created FROM cache ORDER BY created DESC').fetchall():
                size=parse_json(row['artifact'])['size']
                if (max_age_seconds is not None and now-row['created']>max_age_seconds) or (max_bytes is not None and used+size>max_bytes):
                    removed+=self.db.execute('DELETE FROM cache WHERE key=?',(row['key'],)).rowcount
                else: used+=size
        return {'removed_entries':removed,'logical_bytes':used}
    def memory_prune(self,scope,max_age_seconds):
        if self.memory_backend is not None: return self.memory_backend.prune(scope,max_age_seconds)
        from .contracts import integer
        integer(max_age_seconds,'memory age',0,10**10)
        with self.db: return self.db.execute('DELETE FROM memory WHERE scope=? AND created<?',(scope,time.time()-max_age_seconds)).rowcount
    def cache_clear(self):
        if self.cache_backend is not None: return self.cache_backend.clear()
        with self.db: return self.db.execute('DELETE FROM cache').rowcount
    def memory_set(self,scope,key,value):
        if self.memory_backend is not None: return self.memory_backend.set(scope,key,value)
        raw=canonical(value)
        if len(raw.encode())>65536: raise BudgetError('Memory value too large')
        with self.db:
            changed=self.db.execute('''INSERT INTO memory SELECT ?,?,?,? WHERE (SELECT count(*) FROM memory WHERE scope=?)<1000 OR EXISTS(SELECT 1 FROM memory WHERE scope=? AND key=?) ON CONFLICT(scope,key) DO UPDATE SET value=excluded.value,created=excluded.created''',(scope,key,raw,time.time(),scope,scope,key)).rowcount
            if changed!=1: raise BudgetError('Memory scope full')
    def memory_list(self,scope,query=''):
        if self.memory_backend is not None: return self.memory_backend.list(scope,query)
        result=[]
        for r in self.db.execute('SELECT key,value FROM memory WHERE scope=? ORDER BY key',(scope,)):
            if query.casefold() in (r[0]+' '+r[1]).casefold():
                result.append({'key':r[0],'value':parse_json(r[1])})
                if len(result)>=100: break
        return result
    def memory_search(self,scope,query,limit=20):
        if self.memory_backend is not None: return self.memory_backend.search(scope,query,limit)
        if self.settings['retrieval']=='fts5': return self._fts_search(scope,query,limit)
        from .backends import lexical_rank
        return lexical_rank(self.db.execute('SELECT key,value FROM memory WHERE scope=?',(scope,)),query,limit)
    def memory_delete(self,scope,key):
        if self.memory_backend is not None: return self.memory_backend.delete(scope,key)
        with self.db: return self.db.execute('DELETE FROM memory WHERE scope=? AND key=?',(scope,key)).rowcount
    def _init_fts(self):
        try:
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='memory_fts'").fetchone(): return
            with self.db:
                self.db.execute('BEGIN IMMEDIATE')
                if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='memory_fts'").fetchone(): return
                self.db.execute("CREATE VIRTUAL TABLE memory_fts USING fts5(scope UNINDEXED,key,value,content='memory',content_rowid='rowid')")
                self.db.execute("CREATE TRIGGER memory_ai AFTER INSERT ON memory BEGIN INSERT INTO memory_fts(rowid,scope,key,value) VALUES(new.rowid,new.scope,new.key,new.value); END")
                self.db.execute("CREATE TRIGGER memory_ad AFTER DELETE ON memory BEGIN INSERT INTO memory_fts(memory_fts,rowid,scope,key,value) VALUES('delete',old.rowid,old.scope,old.key,old.value); END")
                self.db.execute("CREATE TRIGGER memory_au AFTER UPDATE ON memory BEGIN INSERT INTO memory_fts(memory_fts,rowid,scope,key,value) VALUES('delete',old.rowid,old.scope,old.key,old.value); INSERT INTO memory_fts(rowid,scope,key,value) VALUES(new.rowid,new.scope,new.key,new.value); END")
                self.db.execute("INSERT INTO memory_fts(memory_fts) VALUES('rebuild')")
        except sqlite3.OperationalError: raise PipelineError('SQLite FTS5 unavailable') from None
    def _fts_search(self,scope,query,limit):
        import re
        from .contracts import integer
        integer(limit,'search limit',1,100)
        words=word_tokens(query.casefold())[:50]
        if not words: return []
        match=' OR '.join('"'+w+'"' for w in words)
        return [{'key':r[0],'value':parse_json(r[1]),'score':-r[2]} for r in self.db.execute('SELECT key,value,bm25(memory_fts) FROM memory_fts WHERE memory_fts MATCH ? AND scope=? ORDER BY bm25(memory_fts),key LIMIT ?',(match,scope,limit))]
    def cache_rows(self):
        return self.cache_backend.rows() if self.cache_backend is not None else [dict(r) for r in self.db.execute('SELECT * FROM cache')]
    def run_rows(self, limit=None, *, offset=0, status=None, pipeline=None):
        from .contracts import integer
        sql='SELECT id,pipeline,status,started,ended FROM runs'; params=[]; clauses=[]
        for column,value in (('status',status),('pipeline',pipeline)):
            if value is not None: clauses.append(column+'=?'); params.append(value)
        if clauses: sql+=' WHERE '+' AND '.join(clauses)
        sql+=' ORDER BY started DESC'
        if limit is not None:
            integer(limit,'run limit',1,10000); integer(offset,'run offset',0,2**63-1)
            sql+=' LIMIT ? OFFSET ?'; params.extend((limit,offset))
        elif offset: raise PipelineError('Run offset requires a limit')
        return [dict(r) for r in self.db.execute(sql,params)]
    def artifact_rows(self, limit=None):
        sql="SELECT run,id,artifact,sources FROM nodes WHERE status='completed'"
        if limit is None: return [dict(r) for r in self.db.execute(sql)]
        return [dict(r) for r in self.db.execute(sql+" ORDER BY rowid DESC LIMIT ?",(limit,))][::-1]
    def counters(self,rid): return {r['name']:r['value'] for r in self.db.execute('SELECT name,value FROM counters WHERE run=?',(rid,))}
    def has_dead_letters(self,rid): return self.db.execute('SELECT 1 FROM dead_letters WHERE run=? LIMIT 1',(rid,)).fetchone() is not None
    def iter_events(self,rid,*,after=None,limit=None,event=None):
        from .contracts import integer
        sql='SELECT * FROM events WHERE run=?'; params=[rid]
        if after is not None:
            integer(after,'event cursor',0,2**63-1); sql+=' AND seq>?'; params.append(after)
        if event is not None: sql+=' AND event=?'; params.append(event)
        sql+=' ORDER BY seq'
        if limit is not None:
            integer(limit,'event limit',1,10000); sql+=' LIMIT ?'; params.append(limit)
        for row in self.db.execute(sql,params): yield dict(row)
    def events(self,rid): return list(self.iter_events(rid))
    def node_statuses(self,rid):
        return [dict(r) for r in self.db.execute('SELECT id,status FROM nodes WHERE run=? ORDER BY rowid',(rid,))]
    def dead_count(self,rid): return self.db.execute('SELECT count(*) FROM dead_letters WHERE run=?',(rid,)).fetchone()[0]
    def artifact_references(self, digest=None):
        sql='SELECT run,id,artifact,sources FROM nodes WHERE artifact IS NOT NULL'
        if digest is None: return [dict(r) for r in self.db.execute(sql)]
        self.path(digest)
        return [dict(r) for r in self.db.execute(sql+" AND json_extract(artifact,'$.digest')=? ORDER BY rowid",(digest,))]
    def referenced_digests(self):
        result=set()
        for table in ('nodes','cache','batches'):
            for row in self.db.execute(f'SELECT artifact FROM {table} WHERE artifact IS NOT NULL'):
                result.add(parse_json(row[0])['digest'])
        for row in self.db.execute('SELECT sources FROM nodes'):
            result.update(parse_json(row[0]))
        return result
    def backup_journal(self,relative):
        """Create a consistent SQLite journal snapshot; never overwrite a previous backup."""
        from .security import safe_path
        path=safe_path(self.root,relative,write=True)
        if path.suffix!='.sqlite': raise PipelineError('Use a .sqlite backup destination')
        path.parent.mkdir(parents=True,exist_ok=True)
        fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.journal-'); os.close(fd)
        try:
            destination=sqlite3.connect(tmp)
            try: self.db.backup(destination)
            finally: destination.close()
            from .durability import publish_new
            with open(tmp, "rb") as snapshot:
                os.fsync(snapshot.fileno())
            publish_new(Path(tmp),path)
        finally: Path(tmp).unlink(missing_ok=True)
        return {'path':relative,'note':'Journal only; back up the workspace and artifact blobs separately.'}
    def close(self):
        try:
            close=getattr(self.cache_backend,'close',None)
            if close: close()
        finally: self.db.close()
    def event(self, run, node, event, detail=None):
        self.db.execute('INSERT INTO events(run,node,event,at,detail) VALUES(?,?,?,?,?)',(run,node,event,time.time(),canonical(detail or {}))); self.db.commit()
    def create(self,pipeline):
        rid=uuid.uuid4().hex
        with self.db:
            self.db.execute('INSERT INTO runs(id,pipeline,snapshot,status,started) VALUES(?,?,?,?,?)',(rid,pipeline.id,canonical(pipeline.snapshot()),'pending',time.time()))
            self.db.executemany('INSERT INTO nodes(run,id,status) VALUES(?,?,?)',[(rid,n.id,'pending') for n in pipeline.nodes])
        return rid
    def run(self,rid):
        row=self.db.execute('SELECT * FROM runs WHERE id=?',(rid,)).fetchone()
        if row is None: raise PipelineError('Unknown run')
        return dict(row)
    @contextmanager
    def ownership(self,rid):
        if not hex_digest(rid,32): raise PipelineError('Invalid run ID')
        path=self.home / (rid+'.lock')
        if path.is_symlink() or getattr(path,'is_junction',lambda:False)() or (path.exists() and (not path.is_file() or path.stat().st_nlink>1)): raise PipelineError('Unsafe run lock')
        fd=os.open(path,os.O_RDWR|os.O_CREAT|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)|getattr(os,'O_BINARY',0),0o600)
        with os.fdopen(fd,'r+b') as f:
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1: raise PipelineError('Unsafe run lock descriptor')
            if os.name=='posix': os.fchmod(f.fileno(),0o600)
            f.seek(0,2)
            if f.tell()==0: f.write(b'0'); f.flush()
            f.seek(0)
            try:
                if os.name=='nt':
                    import msvcrt
                    msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            except OSError: raise PipelineError('Run already owned by another executor') from None
            try: yield
            finally:
                if os.name=='nt':
                    f.seek(0); msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
                else: fcntl.flock(f.fileno(),fcntl.LOCK_UN)
    def recover_interrupted(self,rid):
        # Caller must hold ownership. Never mark a live executor interrupted.
        with self.db:
            changed=self.db.execute("UPDATE runs SET status='failed',ended=? WHERE id=? AND status='running'",(time.time(),rid)).rowcount
            if changed: self.db.execute("UPDATE nodes SET status='interrupted' WHERE run=? AND status='running'",(rid,))
        if changed: self.event(rid,None,'run.interrupted')
    def claim(self,rid):
        with self.db:
            result=self.db.execute("UPDATE runs SET status='running',ended=NULL WHERE id=? AND status IN ('pending','failed','cancelled','awaiting_approval','completed_with_errors','paused')",(rid,))
            if result.rowcount!=1: raise PipelineError('Run is active, complete, or requires manual recovery')
            self.db.execute('DELETE FROM controls WHERE run=?',(rid,))
    def finish(self,rid,status):
        with self.db: self.db.execute('UPDATE runs SET status=?,ended=? WHERE id=?',(status,time.time(),rid))
    def node_rows(self,rid): return {r['id']:dict(r) for r in self.db.execute('SELECT * FROM nodes WHERE run=? ORDER BY rowid',(rid,))}
    def node(self,rid,nid,status,artifact=None,error=None,sources=()):
        with self.db:
            self.db.execute('UPDATE nodes SET status=?,artifact=?,error=?,sources=?,attempts=attempts+? WHERE run=? AND id=?',(status,canonical(artifact.dict()) if artifact else None,error,canonical(list(sources)),int(status=='running'),rid,nid))
    def complete_node(self,rid,nid,a,limits,sources,*,reserved=False):
        with self.db:
            for name,amount,maximum in ([] if reserved else [('records',a.records,limits.total_records),('bytes',a.size,limits.total_bytes)]):
                self.db.execute('INSERT OR IGNORE INTO counters VALUES(?,?,0)',(rid,name))
                if self.db.execute('UPDATE counters SET value=value+? WHERE run=? AND name=? AND value+?<=?',(amount,rid,name,amount,maximum)).rowcount!=1: raise BudgetError(name+' budget exhausted')
            self.db.execute("UPDATE nodes SET status='completed',artifact=?,error=NULL,sources=? WHERE run=? AND id=?",(canonical(a.dict()),canonical(list(sources)),rid,nid))
    def budget(self,rid,kind,maximum):
        column={'model':'model_calls','tool':'tool_calls'}[kind]
        with self.db:
            changed=self.db.execute(f'UPDATE runs SET {column}={column}+1 WHERE id=? AND {column}<?',(rid,maximum)).rowcount
            if changed!=1: raise BudgetError(f'{kind} budget exhausted')
    def path(self,digest):
        if not isinstance(digest,str) or len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest): raise PipelineError('Invalid artifact digest')
        path=self.blobs/digest
        if path.is_symlink() or getattr(path,'is_junction',lambda:False)() or (path.exists() and (not path.is_file() or path.stat().st_nlink>1)): raise PipelineError('Unsafe artifact file')
        return path
    def descriptor(self,digest,*,verify=True,completed_only=True):
        self.path(digest)
        sql="SELECT artifact FROM nodes WHERE artifact IS NOT NULL AND json_extract(artifact,'$.digest')=?"
        if completed_only: sql+=" AND status='completed'"
        row=self.db.execute(sql+" ORDER BY rowid LIMIT 1",(digest,)).fetchone()
        if row:
            a=Artifact(**parse_json(row[0]))
            if verify: self.verify(a)
            return a
        raise PipelineError('Unknown completed artifact')
    @contextmanager
    def open_blob(self, a):
        # State is trusted local storage; still refuse symlink/hardlink substitution.
        path=self.path(a.digest)
        fd=os.open(path,os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0))
        with os.fdopen(fd,'rb') as f:
            st=os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_size!=a.size:
                raise PipelineError('Artifact integrity mismatch')
            yield f
    @staticmethod
    def check_blob(a,digest,size,count):
        if digest!=a.digest or size!=a.size or count!=a.records:
            raise PipelineError('Artifact integrity mismatch')
    def verify(self,a,stream=None):
        if stream is None:
            with self.open_blob(a) as f: self.verify(a,f)
            return
        h=hashlib.sha256(); size=count=0
        for chunk in iter(lambda:stream.read(262144),b''):
            size+=len(chunk); count+=chunk.count(b'\n'); h.update(chunk)
        self.check_blob(a,h.hexdigest(),size,count)
        stream.seek(0)
    def records(self,a):
        with self.open_blob(a) as f:
            self.verify(a,f)
            for line in f: yield parse_json(line.decode('utf-8'))
    def control(self,rid,action=None):
        if action is not None:
            if action not in ('pause','cancel'): raise PipelineError('Invalid control')
            with self.db:
                changed=self.db.execute("INSERT INTO controls SELECT ?,? WHERE EXISTS(SELECT 1 FROM runs WHERE id=? AND status='running') ON CONFLICT(run) DO UPDATE SET action=CASE WHEN controls.action='cancel' THEN 'cancel' ELSE excluded.action END",(rid,action,rid)).rowcount
                if changed!=1: raise PipelineError('Run is not active')
        row=self.db.execute('SELECT action FROM controls WHERE run=?',(rid,)).fetchone()
        return row[0] if row else None
    def reserve(self,rid,amounts):
        # Atomic logical budget reservation, including across concurrent nodes and resumes.
        with self.db:
            for name,amount,maximum in amounts:
                self.db.execute('INSERT OR IGNORE INTO counters VALUES(?,?,0)',(rid,name))
                if self.db.execute('UPDATE counters SET value=value+? WHERE run=? AND name=? AND value+?<=?',(amount,rid,name,amount,maximum)).rowcount!=1: raise BudgetError(name+' budget exhausted')
    def batch_rows(self,rid,nid):
        return [dict(r) for r in self.db.execute('SELECT * FROM batches WHERE run=? AND node=? ORDER BY ordinal',(rid,nid))]
    def commit_batch(self,rid,nid,ordinal,offset,a,failures,maximum):
        with self.db:
            count=self.db.execute('SELECT count(*) FROM dead_letters WHERE run=? AND node=?',(rid,nid)).fetchone()[0]
            if count+len(failures)>maximum: raise BudgetError('Failed record threshold exceeded')
            self.db.execute('INSERT INTO batches VALUES(?,?,?,?,?)',(rid,nid,ordinal,offset,canonical(a.dict())))
            self.db.executemany('INSERT INTO dead_letters VALUES(?,?,?,?,?)',[(rid,nid,i,canonical(row),error) for i,row,error in failures])
    def clear_input_failures(self,rid,nid):
        with self.db:
            self.db.execute('DELETE FROM dead_letters WHERE run=? AND node=?',(rid,nid))

    def quarantine_input(self,rid,nid,offset,record,code,maximum):
        raw=canonical(record)
        with self.db:
            # One statement serialises the check and insert under SQLite's write lock.
            changed=self.db.execute('INSERT INTO dead_letters SELECT ?,?,?,?,? WHERE (SELECT count(*) FROM dead_letters WHERE run=? AND node=?)<?',(rid,nid,offset,raw,code,rid,nid,maximum)).rowcount
            if changed!=1: raise BudgetError('Failed input record threshold exceeded')

    def dead_letters(self,rid,nid=None):
        sql='SELECT * FROM dead_letters WHERE run=?'; params=[rid]
        if nid is not None: sql+=' AND node=?'; params.append(nid)
        return [dict(r) for r in self.db.execute(sql+' ORDER BY node,offset',params)]
    def _publish_blob(self,tmp,a):
        dest=self.path(a.digest)
        if dest.exists(): self.verify(a)
        else:
            os.replace(tmp,dest)
            from .durability import sync_directory
            sync_directory(dest.parent)
        return a

    async def _put_batch_bytes(self,raw,count,limits):
        # Internal only: bytes are produced by the strict canonical encoder in
        # Engine._batch, never accepted directly from a user or provider.
        if len(raw)>limits.max_bytes or count>limits.max_records:
            raise BudgetError('Artifact limit exceeded')
        if raw.count(b'\n')!=count or (raw and not raw.endswith(b'\n')):
            raise PipelineError('Invalid batch framing')
        a=Artifact(hashlib.sha256(raw).hexdigest(),count,len(raw))
        fd,name=tempfile.mkstemp(dir=self.blobs,prefix='.partial-'); tmp=Path(name)
        try:
            with os.fdopen(fd,'wb') as f:
                f.write(raw); f.flush(); os.fsync(f.fileno())
            return self._publish_blob(tmp,a)
        finally: tmp.unlink(missing_ok=True)

    async def _combine_batches(self,parts,limits):
        # These are journal-owned canonical batches, not arbitrary input files.
        # Verify each descriptor against the bytes actually copied; no output
        # becomes visible until all parts pass and the temporary file is synced.
        import asyncio
        count=sum(a.records for a in parts); size=sum(a.size for a in parts)
        if count>limits.max_records or size>limits.max_bytes:
            raise BudgetError('Batch aggregate exceeds artifact limits')
        if len(parts)==1:
            with self.open_blob(parts[0]) as stream:
                self.verify(parts[0],stream)
                if parts[0].size:
                    stream.seek(-1,os.SEEK_END)
                    if stream.read(1)!=b'\n': raise PipelineError('Invalid batch framing')
            return parts[0]
        if not parts: return await self._put_batch_bytes(b'',0,limits)
        h=hashlib.sha256()
        fd,name=tempfile.mkstemp(dir=self.blobs,prefix='.partial-'); tmp=Path(name)
        try:
            with os.fdopen(fd,'wb') as dest:
                for a in parts:
                    ph=hashlib.sha256(); nbytes=nlines=0; last=b''
                    with self.open_blob(a) as src:
                        while chunk:=src.read(262144):
                            nbytes+=len(chunk); nlines+=chunk.count(b'\n'); last=chunk[-1:]
                            if nbytes>a.size or nlines>a.records: raise PipelineError('Artifact integrity mismatch')
                            ph.update(chunk); h.update(chunk); dest.write(chunk)
                            await asyncio.sleep(0)
                    self.check_blob(a,ph.hexdigest(),nbytes,nlines)
                    if nbytes and last!=b'\n': raise PipelineError('Invalid batch framing')
                dest.flush(); os.fsync(dest.fileno())
            return self._publish_blob(tmp,Artifact(h.hexdigest(),count,size))
        finally: tmp.unlink(missing_ok=True)

    async def put(self,records,limits):
        return await self._put(records,limits)

    async def _put(self,records,limits,*,encoded=False):
        # encoded=True is internal to the exact whole-record dedup path.
        import asyncio
        h=hashlib.sha256(); size=count=0
        fd,name=tempfile.mkstemp(dir=self.blobs,prefix='.partial-'); tmp=Path(name)
        try:
            with os.fdopen(fd,'wb') as f:
                async for record in records:
                    raw=record if encoded else (canonical(record)+'\n').encode(); size+=len(raw); count+=1
                    if size>limits.max_bytes or count>limits.max_records: raise BudgetError('Artifact limit exceeded')
                    f.write(raw); h.update(raw)
                    if count%256==0: await asyncio.sleep(0)
                f.flush(); os.fsync(f.fileno())
            return self._publish_blob(tmp,Artifact(h.hexdigest(),count,size))
        finally: tmp.unlink(missing_ok=True)
