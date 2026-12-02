"""Regression coverage for the feature-frozen optimisation release."""
import asyncio
import hashlib
import math
import sqlite3
import struct
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest
from agentic_pipeline import PipelineError
from agentic_pipeline.contracts import canonical
from agentic_pipeline.providers import Model
from agentic_pipeline.retrieval import encode_vector, decode_vector, cached_embeddings, cosine
from agentic_pipeline.storage import Artifact, Store


def test_fresh_journal_indexes(tmp_path):
    store=Store(tmp_path)
    digest='a'*64; descriptor=Artifact(digest,1,8)
    try:
        with store.db:
            store.db.execute("INSERT INTO nodes(run,id,status,artifact) VALUES('run','node','completed',?)",(canonical(descriptor.dict()),))
            store.db.execute("INSERT INTO runs(id,pipeline,snapshot,status,started) VALUES('run','test','{}','completed',1)")
        assert store.db.execute('PRAGMA user_version').fetchone()[0]==2
        assert store.descriptor(digest,verify=False)==descriptor
        assert store.run_rows()[0]['id']=='run'
        plan=store.db.execute("EXPLAIN QUERY PLAN SELECT artifact FROM nodes WHERE artifact IS NOT NULL AND json_extract(artifact,'$.digest')=? AND status='completed' ORDER BY rowid LIMIT 1",(digest,)).fetchall()
        assert any('nodes_artifact_digest' in r[3] for r in plan)
    finally: store.close()


def test_unversioned_nonempty_journal_rejected(tmp_path):
    home=tmp_path/'.pipeline'; home.mkdir()
    with sqlite3.connect(home/'runs.sqlite') as db:
        db.execute('CREATE TABLE existing(value TEXT)')
        db.execute("INSERT INTO existing VALUES('keep')")
    with pytest.raises(PipelineError,match='Unversioned journal'): Store(tmp_path)
    with sqlite3.connect(home/'runs.sqlite') as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==0
        assert db.execute('SELECT value FROM existing').fetchone()[0]=='keep'


def test_existing_store_no_schema_writes(tmp_path):
    store=Store(tmp_path)
    try:
        store.db.execute('BEGIN IMMEDIATE')
        # Readers should not need a DDL write lock after initialisation.
        other=Store(tmp_path,journal_only=True)
        try: assert other.run_rows()==[]
        finally: other.close()
    finally:
        store.db.rollback();store.close()


def test_unknown_schema_version_fails(tmp_path):
    store=Store(tmp_path);store.db.execute('PRAGMA user_version=999');store.close()
    with pytest.raises(PipelineError,match='Unsupported journal schema'):Store(tmp_path)


@pytest.mark.parametrize('v',[[0.1,-0.0,math.pi,1e-100],[1,2**60+1,-3.5],[1,2]])
def test_lossless_vectors(v):
    raw=encode_vector(v); result=decode_vector(raw)
    assert result==v and [type(x) for x in result]==[type(x) for x in v]
    if all(type(x) is float for x in v):
        assert isinstance(raw,bytes)
        assert struct.pack(f'<{len(v)}d',*result)==struct.pack(f'<{len(v)}d',*v)
    else: assert raw.startswith(b'APJ\x01')


@pytest.mark.parametrize('raw',[b'',b'APV\x02'+b'\0'*10,b'APV\x01\x01\x00',b'APV\x01\x00\x00',b'APV\x01\x01\x00'+struct.pack('<d',math.nan),b'APV\x01\x01\x00'+struct.pack('<d',0.)])
def test_bad_binary_rejected(raw):
    with pytest.raises(PipelineError): decode_vector(raw)


def test_binary_cache_and_batched_reads(tmp_path):
    store=Store(tmp_path); model=Model('http://127.0.0.1:11434','embed',protocol='ollama',expected_digest='a'*64,embeddings=True)
    provider=SimpleNamespace(model=model)
    class Context:
        def __init__(self): self.store=store;self.calls=0
        async def embed(self,provider,texts): self.calls+=1;return [[.25,.5] for _ in texts]
    ctx=Context();texts=['old','new','old']; key=hashlib.sha256(canonical([asdict(model),'old']).encode()).hexdigest(); raw=encode_vector([.5,.25])
    try:
        with store.db: store.db.execute('INSERT INTO embedding_cache VALUES(?,?,?,?)',(key,raw,len(raw),1.0))
        assert asyncio.run(cached_embeddings(ctx,provider,texts,True))==[[.5,.25],[.25,.5],[.5,.25]]
        assert ctx.calls==1
        row=store.db.execute('SELECT vector,bytes,created FROM embedding_cache WHERE key=?',(key,)).fetchone()
        assert isinstance(row[0],bytes) and row[1]==len(row[0]) and row[2]==1.
        queries=[];store.db.set_trace_callback(queries.append)
        assert asyncio.run(cached_embeddings(ctx,provider,texts,True))==[[.5,.25],[.25,.5],[.5,.25]]
        assert ctx.calls==1
        assert len([q for q in queries if q.startswith('SELECT key,vector')])==1
        assert not any(q.startswith(('INSERT','UPDATE','DELETE')) for q in queries)
    finally:store.close()


def test_cosine_equivalence():
    q=[.001,.5,-.2]; candidates=[[.1,.2,.3],[-.1,.4,.5],[.1,.2,.3]]
    assert [cosine(q,v) for v in candidates]==[cosine(q,v,math.hypot(*q)) for v in candidates]


def test_event_cursor_and_filtered_run_pages(tmp_path):
    s=Store(tmp_path)
    try:
        with s.db:
            s.db.executemany("INSERT INTO runs(id,pipeline,snapshot,status,started) VALUES(?,?,'{}',?,?)",[(str(i),'p','completed' if i%2 else 'failed',i) for i in range(10)])
        for i in range(5): s.event('r','n','a' if i%2 else 'b')
        assert [r['id'] for r in s.run_rows(2,offset=1,status='completed')]==['7','5']
        events=s.events('r'); assert list(s.iter_events('r',after=events[1]['seq'],limit=2))==events[2:4]
        assert len(list(s.iter_events('r',event='a')))==2
        with pytest.raises(PipelineError):list(s.iter_events('r',limit=10001))
    finally:s.close()


def test_lazy_sdk_and_cli():
    src=Path(__file__).resolve().parents[1]/'src'
    code="import sys; import agentic_pipeline.cli; assert 'agentic_pipeline.engine' not in sys.modules; from agentic_pipeline import Engine; assert Engine.__name__=='Engine'"
    subprocess.run([sys.executable,'-c',f'import sys;sys.path.insert(0,{str(src)!r});'+code],check=True)
