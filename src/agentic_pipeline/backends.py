"""Bounded optional local memory and cache backends. Execution journal stays transactional."""
from __future__ import annotations
from .validation_primitives import word_tokens
from typing import Protocol, Any
from pathlib import Path
from threading import RLock
from collections import OrderedDict
import hashlib, os, tempfile, time, re, heapq
from .contracts import canonical, parse_json, ident, integer, ConfigError, BudgetError, PipelineError
from .security import safe_path

class MemoryStore(Protocol):
    def set(self,scope:str,key:str,value:Any)->None: ...
    def list(self,scope:str,query:str='')->list[dict]: ...
    def search(self,scope:str,query:str,limit:int=20)->list[dict]: ...
    def delete(self,scope:str,key:str)->int: ...
    def prune(self,scope:str,age:int)->int: ...

DEFAULT={'memory':'sqlite','cache':'sqlite','retrieval':'lexical'}
OPTIONS={'memory':['sqlite','json','ram','postgresql','disabled'],'cache':['sqlite','ram','redis','valkey','disabled'],'retrieval':['lexical','fts5']}

def settings(root):
    path=safe_path(root,'storage.json')
    raw=parse_json(path.read_text()) if path.exists() and path.stat().st_size<=4096 else {} if not path.exists() else None
    if not isinstance(raw,dict) or set(raw)-OPTIONS.keys(): raise ConfigError('Invalid storage configuration')
    result={**DEFAULT,**raw}
    if any(v not in OPTIONS[k] for k,v in result.items()): raise ConfigError('Unsupported storage backend')
    if result['retrieval']=='fts5' and result['memory']!='sqlite': raise ConfigError('FTS5 requires SQLite memory')
    return result

def atomic_json(path:Path,value):
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.pending-')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            f.write(canonical(value)); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally: Path(tmp).unlink(missing_ok=True)

_LOCK=RLock(); _RAM=OrderedDict(); _CACHE=OrderedDict()

def lexical_rank(rows,query,limit=20):
    """Rank canonical JSON values identically across local and external stores."""
    integer(limit,'search limit',1,100)
    terms=set(word_tokens(query.casefold()))
    if not terms: return []
    def scored():
        for key,raw in rows:
            score=len(terms.intersection(word_tokens((key+' '+raw).casefold())))
            if score: yield (-score,key,raw)
    return [{'key':key,'value':parse_json(raw),'score':-score} for score,key,raw in heapq.nsmallest(limit,scored())]

class LocalMemory:
    def __init__(self,store,mode): self.store=store; self.mode=mode
    def _operate(self,scope,fn,write=False):
        ident(scope)
        if self.mode=='disabled':
            if write: raise ConfigError('Memory disabled')
            return fn({})
        key=(str(self.store.root),scope)
        with _LOCK:
            if self.mode=='ram':
                if key not in _RAM and write:
                    if len(_RAM)>=16: raise BudgetError('RAM memory scope limit')
                    _RAM[key]={}
                rows=_RAM.get(key,{})
                return parse_json(canonical(fn(rows)))
            # State directory is private and existing Store checks its root.
            from .security import private_directory
            directory=self.store.home/'memory-json'; private_directory(directory)
            if directory.is_symlink(): raise PipelineError('Unsafe memory directory')
            path=directory/(scope+'.json')
            with self.store.ownership(hashlib.sha256(('memory:'+scope).encode()).hexdigest()[:32]):
                if path.is_symlink() or getattr(path,'is_junction',lambda:False)() or (path.exists() and (not path.is_file() or path.stat().st_nlink!=1 or path.stat().st_size>8*1024**2)): raise PipelineError('Unsafe memory file')
                rows=parse_json(path.read_text()) if path.exists() else {}
                result=fn(rows)
                if write:
                    if len(canonical(rows).encode())>8*1024**2: raise BudgetError('Memory scope byte limit')
                    atomic_json(path,rows)
                return result
    def set(self,scope,key,value):
        ident(key); raw=canonical(value)
        if len(raw.encode())>65536: raise BudgetError('Memory value too large')
        def change(rows):
            if len(rows)>=1000 and key not in rows: raise BudgetError('Memory scope full')
            previous=rows.get(key); rows[key]={'value':parse_json(raw),'created':time.time()}
            if len(canonical(rows).encode())>(2 if self.mode=='ram' else 8)*1024**2:
                if previous is None: del rows[key]
                else: rows[key]=previous
                raise BudgetError('Memory scope byte limit')
        self._operate(scope,change,True)
    def list(self,scope,query=''):
        return self._operate(scope,lambda rows:[{'key':k,'value':rows[k]['value']} for k in sorted(rows) if query.casefold() in (k+' '+canonical(rows[k]['value'])).casefold()][:100])
    def search(self,scope,query,limit=20):
        integer(limit,'search limit',1,100)
        return self._operate(scope,lambda rows:lexical_rank(((k,canonical(v['value'])) for k,v in rows.items()),query,limit))
    def delete(self,scope,key): return self._operate(scope,lambda rows:int(rows.pop(key,None) is not None),True)
    def prune(self,scope,age):
        integer(age,'memory age',0,10**10)
        def prune(rows):
            keys=[k for k,v in rows.items() if v['created']<time.time()-age]
            for k in keys: del rows[k]
            return len(keys)
        return self._operate(scope,prune,True)

class CacheStore(Protocol):
    def get(self,key:str)->Any: ...
    def put(self,key:str,artifact:Any)->None: ...

class RamCache:
    def __init__(self,store,mode): self.store=store; self.mode=mode; self.prefix=str(store.root)
    def get(self,key):
        with _LOCK:
            k=(self.prefix,key); row=_CACHE.get(k) if self.mode=='ram' else None
            if row:
                try: self.store.verify(row[0])
                except (OSError,PipelineError): _CACHE.pop(k,None); return None
                _CACHE.move_to_end(k); return row[0]
    def put(self,key,a):
        if self.mode!='ram': return
        with _LOCK:
            k=(self.prefix,key); _CACHE[k]=(a,time.time()); _CACHE.move_to_end(k)
            while len(_CACHE)>1000: _CACHE.popitem(last=False)
    def rows(self):
        with _LOCK: return [{'key':k[1],'artifact':canonical(a.dict()),'created':t} for k,(a,t) in _CACHE.items() if k[0]==self.prefix and self.mode=='ram']
    def prune(self,max_age_seconds=None,max_bytes=None):
        if max_age_seconds is not None: integer(max_age_seconds,'cache age',0,10**10)
        if max_bytes is not None: integer(max_bytes,'cache bytes',0,2**40)
        with _LOCK:
            used=removed=0
            for k,(a,t) in reversed(list(_CACHE.items())):
                if k[0]!=self.prefix: continue
                if (max_age_seconds is not None and time.time()-t>max_age_seconds) or (max_bytes is not None and used+a.size>max_bytes): del _CACHE[k]; removed+=1
                else: used+=a.size
            return {'removed_entries':removed,'logical_bytes':used}
    def clear(self):
        with _LOCK:
            keys=[k for k in _CACHE if k[0]==self.prefix]
            for k in keys: del _CACHE[k]
            return len(keys)
