"""Exact-byte fast paths and explicitly authorised checkpoint retirement."""
import asyncio
import hashlib
import os
import time

import pytest
from agentic_pipeline import Engine, Pipeline, Limits, PipelineError
from agentic_pipeline.contracts import BudgetError, canonical
from agentic_pipeline.storage import Artifact, Store
from agentic_pipeline.storage_maintenance import retire_checkpoints, reclaim, storage_report


def artifact(run, node):
    import json
    return Artifact(**json.loads(next(n['artifact'] for n in run['nodes'] if n['id']==node)))


def workflow(batch_size, *, fields=None, schema=None):
    config={} if fields is None else {'fields':fields}
    return Pipeline.parse({'id':'exact','nodes':[
        {'id':'load','kind':'input','config':{'path':'data.jsonl'}},
        {'id':'clean','kind':'normalise','depends_on':['load'],'batch_size':batch_size},
        {'id':'unique','kind':'deduplicate','depends_on':['clean'],'config':config,
         **({'output_schema':schema} if schema else {})}]})


@pytest.mark.parametrize('size',[0,1,2,100])
def test_exact_dedup_and_batch_bytes(tmp_path,size):
    rows=[{'b':' café  ','a':True},{'a':True,'b':'café'}, {'a':1,'b':'café'},
          {'a':1.0,'b':'café'}, {'a':1.0,'b':'café'}, {'a':None,'b':'line\n break'}, {'a':None,'b':'line break'}]
    expected=[{'a':True,'b':'café'},{'a':1,'b':'café'},{'a':1.0,'b':'café'},{'a':None,'b':'line break'}]
    (tmp_path/'data.jsonl').write_text(''.join(canonical(r)+'\n' for r in rows),encoding='utf-8')
    e=Engine(tmp_path)
    try:
        run=asyncio.run(e.run(workflow(size))); assert run['status']=='completed'
        a=artifact(run,'unique'); raw=''.join(canonical(r)+'\n' for r in expected).encode()
        assert e.store.path(a.digest).read_bytes()==raw
        assert a.digest==hashlib.sha256(raw).hexdigest()
        # Explicit schema and field-based paths keep their existing semantics.
        run=asyncio.run(e.run(workflow(size,fields=['b'],schema={'type':'object'})))
        assert run['status']=='completed' and artifact(run,'unique').records==2
    finally:e.close()


def test_combine_rejects_corruption_and_limit_without_publish(tmp_path):
    s=Store(tmp_path)
    try:
        limits=Limits(max_records=2)
        a=asyncio.run(s._put_batch_bytes(b'1\n',1,limits)); b=asyncio.run(s._put_batch_bytes(b'2\n',1,limits))
        with pytest.raises(BudgetError):asyncio.run(s._combine_batches([a,b],Limits(max_records=1)))
        s.path(b.digest).write_bytes(b'3\n')
        with pytest.raises(PipelineError,match='integrity'):asyncio.run(s._combine_batches([a,b],limits))
        assert not list(s.blobs.glob('.partial-*'))
        assert not s.path(hashlib.sha256(b'1\n2\n').hexdigest()).exists()
    finally:s.close()


def test_retire_only_verified_completed_checkpoints(tmp_path):
    (tmp_path/'data.jsonl').write_text(''.join(canonical({'a':i,'b':' x '})+'\n' for i in range(6)))
    e=Engine(tmp_path)
    try:
        run=asyncio.run(e.run(workflow(2))); rid=run['id']; assert run['status']=='completed'
        rows=e.store.batch_rows(rid,'clean'); assert len(rows)==3
        with e.store.db:e.store.db.execute('UPDATE runs SET ended=? WHERE id=?',(time.time()-100000,rid))
        for p in e.store.blobs.iterdir():os.utime(p,(time.time()-100000,)*2)
        # A shared checkpoint must remain reachable even after retirement.
        import json
        shared=Artifact(**json.loads(rows[0]['artifact']));e.store.cache_put('shared',shared)
        final=artifact(run,'clean'); before=storage_report(e.store)['blob_bytes']
        preview=retire_checkpoints(e.store); assert preview['retired_nodes']==0 and len(e.store.batch_rows(rid,'clean'))==3
        assert preview['potential_orphan_bytes']==final.size-shared.size
        with pytest.raises(PipelineError,match='explicitly confirm'):retire_checkpoints(e.store,apply=True)
        result=retire_checkpoints(e.store,apply=True,offline_confirm=True)
        assert result['retired_nodes']==1 and not e.store.batch_rows(rid,'clean')
        assert storage_report(e.store)['blob_bytes']==before
        removed=reclaim(e.store,apply=True,offline_confirm=True)
        assert removed['removed_bytes']==preview['potential_orphan_bytes']
        e.store.verify(final); e.store.verify(shared)
        assert any(x['event']=='node.checkpoints_retired' for x in e.store.events(rid))
    finally:e.close()


def test_retirement_refuses_corrupt_or_incomplete_run(tmp_path):
    (tmp_path/'data.jsonl').write_text('{"a":" x "}\n{"a":" y "}\n')
    e=Engine(tmp_path)
    try:
        run=asyncio.run(e.run(workflow(1)));rid=run['id']
        with e.store.db:e.store.db.execute("UPDATE runs SET status='paused',ended=? WHERE id=?",(time.time()-100000,rid))
        assert retire_checkpoints(e.store)['nodes']==[]
        with e.store.db:e.store.db.execute("UPDATE runs SET status='completed' WHERE id=?",(rid,))
        import json
        a=Artifact(**json.loads(e.store.batch_rows(rid,'clean')[0]['artifact']));e.store.path(a.digest).write_bytes(b'!'*a.size)
        with pytest.raises(PipelineError,match='integrity'):retire_checkpoints(e.store,apply=True,offline_confirm=True)
        assert len(e.store.batch_rows(rid,'clean'))==2
    finally:e.close()
