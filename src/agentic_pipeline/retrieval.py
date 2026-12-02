"""Bounded hybrid retrieval over workflow artifacts; no external vector database."""
from .validation_primitives import word_tokens
import math
import hashlib
import time
import struct
import heapq
import re
from dataclasses import asdict
from .providers import checked_vectors
from .contracts import canonical, parse_json, BudgetError, PipelineError


def words(text): return set(word_tokens(text.casefold()))


def cosine(a,b,query_norm=None):
    if len(a)!=len(b): raise PipelineError('Embedding dimension changed')
    return sum(x*y for x,y in zip(a,b))/((math.hypot(*a) if query_norm is None else query_norm)*math.hypot(*b))


_VECTOR_MAGIC=b'APV\x01'
_INTEGER_MAGIC=b'APJ\x01'

def encode_vector(v):
    checked_vectors([v],1)
    # Preserve exact integer arithmetic for non-float vectors.
    if any(type(x) is int for x in v): return _INTEGER_MAGIC+canonical(v).encode('utf-8')
    return _VECTOR_MAGIC+struct.pack('<H',len(v))+struct.pack(f'<{len(v)}d',*v)


def decode_vector(raw):
    if isinstance(raw,bytes) and raw.startswith(_INTEGER_MAGIC):
        if len(raw)>1024*1024: raise PipelineError('Invalid cached vector length')
        try: value=checked_vectors([parse_json(raw[4:].decode('utf-8'))],1)[0]
        except (ValueError,TypeError,RecursionError) as exc: raise PipelineError('Invalid cached integer vector') from exc
        if not any(type(x) is int for x in value): raise PipelineError('Invalid cached integer vector')
        return value
    if not isinstance(raw,bytes) or len(raw)<6 or raw[:4]!=_VECTOR_MAGIC: raise PipelineError('Invalid cached vector format')
    count=struct.unpack_from('<H',raw,4)[0]
    if not 1<=count<=8192 or len(raw)!=6+8*count: raise PipelineError('Invalid cached vector length')
    return checked_vectors([list(struct.unpack_from(f'<{count}d',raw,6))],1)[0]



async def cached_embeddings(ctx, provider, texts, persist):
    if not persist: return await ctx.embed(provider,texts)
    # Only digest-pinned native Ollama models can use this opt-in durable cache.
    # Query inference (outside this helper) verifies installed model identity first.
    profile=asdict(provider.model)
    keys=[hashlib.sha256(canonical([profile,t]).encode()).hexdigest() for t in texts]
    db=ctx.store.db; values=[None]*len(texts); misses=[]
    rows={}
    for offset in range(0,len(keys),128):
        batch=keys[offset:offset+128]
        rows.update((r[0],r[1]) for r in db.execute('SELECT key,vector FROM embedding_cache WHERE key IN ('+','.join('?' for _ in batch)+')',batch))
    for i,key in enumerate(keys):
        if key in rows:
            values[i]=decode_vector(rows[key])
        else: misses.append(i)
    fresh=await ctx.embed(provider,[texts[i] for i in misses]) if misses else []
    if misses: checked_vectors(fresh,len(misses))
    inserts=[]
    for i,v in zip(misses,fresh):
        values[i]=v; raw=encode_vector(v)
        inserts.append((keys[i],raw,len(raw),time.time()))
    checked_vectors(values,len(texts))
    if inserts:
        with db:
            db.executemany('INSERT OR REPLACE INTO embedding_cache VALUES(?,?,?,?)',inserts)
            db.execute('DELETE FROM embedding_cache WHERE key IN (SELECT key FROM embedding_cache ORDER BY created DESC,key LIMIT -1 OFFSET 2048)')
            db.execute('DELETE FROM embedding_cache WHERE key IN (SELECT key FROM (SELECT key,SUM(bytes) OVER (ORDER BY created DESC,key) AS running FROM embedding_cache) WHERE running>33554432)')
    return values


async def retrieve(ctx, records, cfg, provider):
    query=cfg['query']; qwords=words(query); rows=[]; text=[]; size=0
    async for row in records:
        raw=canonical(row); size+=len(raw.encode())
        if len(rows)>=cfg.get('max_items',128) or size>min(ctx.limits.max_bytes,2*1024**2) or len(raw)>8000: raise BudgetError('Hybrid retrieval candidate limit; chunk or filter the input first')
        rows.append(row);text.append(raw)
    if not rows:return
    vector=(await ctx.embed(provider,[query]))[0]; query_norm=math.hypot(*vector); ranked=[]
    for i in range(0,len(text),8):
        vectors=await cached_embeddings(ctx,provider,text[i:i+8],cfg.get('persist_embeddings',False))
        for offset,v in enumerate(vectors,i):
            semantic=max(-1,min(1,cosine(vector,v,query_norm)))
            lexical=len(qwords&words(text[offset]))/max(1,len(qwords))
            weight=cfg.get('semantic_weight',.7)
            score=weight*(semantic+1)/2+(1-weight)*lexical
            ranked.append((score,offset,semantic,lexical))
    for score,offset,semantic,lexical in heapq.nsmallest(cfg.get('limit',5),ranked,key=lambda v:(-v[0],v[1])):
        yield {'score':score,'semantic_score':semantic,'lexical_score':lexical,'source_record':offset+1,'record':rows[offset]}
