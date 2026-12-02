"""Optional loopback database adapters. Drivers are explicitly user-installed.

Credentials are environment-only; no DSNs, remote hosts or arbitrary SQL are accepted.
Live server verification is required before using these adapters operationally.
"""
from __future__ import annotations
import hashlib, os, time
from .contracts import canonical,parse_json,ident,integer,ConfigError,BudgetError,PipelineError


def _port(env,default):
    try: return integer(int(os.environ.get(env,default)),env,1,65535)
    except ValueError: raise ConfigError('Invalid database port') from None


def postgres_options():
    return {'host':'127.0.0.1','hostaddr':'127.0.0.1','port':_port('PIPELINE_PG_PORT',5432),'dbname':os.environ.get('PIPELINE_PG_DATABASE','pipeline'),'user':os.environ.get('PIPELINE_PG_USER','pipeline'),'password':os.environ.get('PIPELINE_PG_PASSWORD',''),'connect_timeout':5,'options':'-c statement_timeout=5000 -c lock_timeout=5000'}


class PostgresMemory:
    """Scoped persistent memory; PostgreSQL does not own run/checkpoint transactions."""
    def __init__(self,store):
        try: import psycopg
        except ImportError: raise ConfigError('PostgreSQL memory requires the optional psycopg driver') from None
        self.driver=psycopg; self.workspace=hashlib.sha256(str(store.root).encode()).hexdigest(); self.options=postgres_options()
        # No connection until an explicit test or memory operation.
    def _connect(self):
        try: return self.driver.connect(**self.options)
        except Exception: raise PipelineError('PostgreSQL connection failed; check local server and environment settings') from None
    def _operation(self,scope,fn,write=False):
        ident(scope)
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute('CREATE TABLE IF NOT EXISTS pipeline_memory_v1 (workspace TEXT NOT NULL, scope TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL, created DOUBLE PRECISION NOT NULL, PRIMARY KEY(workspace,scope,key))')
                    if write:
                        lock=int.from_bytes(hashlib.sha256((self.workspace+':'+scope).encode()).digest()[:8],'big',signed=True)
                        cur.execute('SELECT pg_advisory_xact_lock(%s)',(lock,))
                    return fn(cur)
        except PipelineError: raise
        except Exception: raise PipelineError('PostgreSQL memory operation failed') from None
    def test(self): return self._operation('connection-test',lambda cur:True)
    def set(self,scope,key,value):
        ident(key); raw=canonical(value)
        if len(raw.encode())>65536: raise BudgetError('Memory value too large')
        def change(cur):
            cur.execute('SELECT count(*),coalesce(sum(octet_length(value)),0) FROM pipeline_memory_v1 WHERE workspace=%s AND scope=%s AND key<>%s',(self.workspace,scope,key)); count,size=cur.fetchone()
            if count>=1000 or size+len(raw.encode())>8*1024**2: raise BudgetError('Memory scope full')
            cur.execute('INSERT INTO pipeline_memory_v1 VALUES(%s,%s,%s,%s,%s) ON CONFLICT(workspace,scope,key) DO UPDATE SET value=excluded.value,created=excluded.created',(self.workspace,scope,key,raw,time.time()))
        return self._operation(scope,change,True)
    def _rows(self,scope):
        def read(cur):
            cur.execute('SELECT key,value FROM pipeline_memory_v1 WHERE workspace=%s AND scope=%s ORDER BY key LIMIT 1000',(self.workspace,scope)); return cur.fetchall()
        return self._operation(scope,read)
    def list(self,scope,query=''):
        return [{'key':k,'value':parse_json(v)} for k,v in self._rows(scope) if query.casefold() in (k+' '+v).casefold()][:100]
    def search(self,scope,query,limit=20):
        from .backends import lexical_rank
        integer(limit,'search limit',1,100)
        return lexical_rank(self._rows(scope),query,limit)
    def delete(self,scope,key):
        ident(key)
        def remove(cur):
            cur.execute('DELETE FROM pipeline_memory_v1 WHERE workspace=%s AND scope=%s AND key=%s',(self.workspace,scope,key)); return cur.rowcount
        return self._operation(scope,remove,True)
    def prune(self,scope,age):
        integer(age,'memory age',0,10**10)
        def remove(cur):
            cur.execute('DELETE FROM pipeline_memory_v1 WHERE workspace=%s AND scope=%s AND created<%s',(self.workspace,scope,time.time()-age)); return cur.rowcount
        return self._operation(scope,remove,True)


class RedisCache:
    """Redis/Valkey disposable artifact index with bounded sorted-set inventory."""
    def __init__(self,store):
        try: import redis
        except ImportError: raise ConfigError('Redis/Valkey cache requires the optional redis driver') from None
        self.store=store; self.prefix='pipeline:'+hashlib.sha256(str(store.root).encode()).hexdigest()+':'
        self.client=redis.Redis(host='127.0.0.1',port=_port('PIPELINE_REDIS_PORT',6379),password=os.environ.get('PIPELINE_REDIS_PASSWORD') or None,socket_timeout=5,socket_connect_timeout=5,decode_responses=True)
    def test(self):
        try: return bool(self.client.ping())
        except Exception: raise PipelineError('Local Redis/Valkey connection failed') from None
    def close(self): self.client.close()
    def _key(self,key): return self.prefix+'item:'+hashlib.sha256(key.encode()).hexdigest()
    @property
    def index(self): return self.prefix+'index'
    def get(self,key):
        from .storage import Artifact
        try:
            raw=self.client.get(self._key(key))
            if raw is None: return None
            a=Artifact(**parse_json(raw)['artifact']); self.store.verify(a); return a
        except Exception: return None  # cache outage is a miss, never an execution failure
    def put(self,key,a):
        try:
            with self.client.pipeline(transaction=True) as p:
                p.set(self._key(key),canonical({'key':key,'artifact':a.dict(),'created':time.time()}),ex=86400); p.zadd(self.index,{self._key(key):time.time()}); p.zremrangebyrank(self.index,0,-1001); p.expire(self.index,86400); p.execute()
        except Exception: return
    def rows(self):
        try:
            keys=self.client.zrevrange(self.index,0,999); values=self.client.mget(keys) if keys else []
            return [{**v,'artifact':canonical(v['artifact'])} for raw in values if raw for v in [parse_json(raw)]]
        except Exception: raise PipelineError('Local cache inventory unavailable') from None
    def prune(self,max_age_seconds=None,max_bytes=None):
        if max_age_seconds is not None: integer(max_age_seconds,'cache age',0,10**10)
        if max_bytes is not None: integer(max_bytes,'cache bytes',0,2**40)
        removed=used=0
        try:
            for row in self.rows():
                size=parse_json(row['artifact'])['size']
                if (max_age_seconds is not None and time.time()-row['created']>max_age_seconds) or (max_bytes is not None and used+size>max_bytes):
                    k=self._key(row['key']); self.client.delete(k); self.client.zrem(self.index,k); removed+=1
                else: used+=size
            return {'removed_entries':removed,'logical_bytes':used}
        except PipelineError: raise
        except Exception: raise PipelineError('Local cache pruning failed') from None
    def clear(self): return self.prune(max_age_seconds=0)['removed_entries']
