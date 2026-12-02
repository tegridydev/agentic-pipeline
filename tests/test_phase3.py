"""Storage lifecycle and processor semantics regressions (synthetic data only)."""
import asyncio
import hashlib
import os
import time
from types import SimpleNamespace

import pytest
from agentic_pipeline import Engine, Pipeline, PipelineError, Limits
from agentic_pipeline.contracts import canonical, BudgetError
from agentic_pipeline.processors import transform
from agentic_pipeline.storage import Store, Artifact
from agentic_pipeline.storage_maintenance import storage_report, reclaim


def blob(store, payload, *, age=100000):
    digest=hashlib.sha256(payload).hexdigest()
    path=store.blobs/digest
    path.write_bytes(payload)
    os.utime(path,(time.time()-age,time.time()-age))
    return Artifact(digest,payload.count(b'\n'),len(payload))


def test_reclamation_preserves_all_reference_types(tmp_path):
    store=Store(tmp_path)
    try:
        node, cache, batch, source, orphan, recent = [blob(store, f'{n}\n'.encode(), age=0 if n==6 else 100000) for n in range(1,7)]
        with store.db:
            store.db.execute("INSERT INTO nodes(run,id,status,artifact,sources) VALUES('r','n','paused',?,?)",(canonical(node.dict()),canonical([source.digest])))
            store.db.execute('INSERT INTO cache VALUES(?,?,?)',('key',canonical(cache.dict()),time.time()))
            store.db.execute('INSERT INTO batches VALUES(?,?,?,?,?)',('r','n',0,1,canonical(batch.dict())))
        (store.blobs/'.partial-leftover').write_bytes(b'partial')
        (store.blobs/'unknown.txt').write_bytes(b'unknown')
        report=storage_report(store,warn_bytes=0)
        assert report['blob_storage']['referenced']['files']==4
        assert report['blob_storage']['orphan']['files']==2
        assert report['blob_storage']['partial']['files']==1
        assert report['blob_storage']['other']['files']==1
        assert report['warning_threshold_exceeded'] and report['eligible_count']==1
        assert reclaim(store)['removed_count']==0 and store.path(orphan.digest).exists()
        with pytest.raises(PipelineError,match='explicitly confirm'):reclaim(store,apply=True)
        result=reclaim(store,apply=True,offline_confirm=True)
        assert result['removed_count']==1 and result['removed_bytes']==orphan.size
        assert not store.path(orphan.digest).exists()
        for a in (node,cache,batch,source,recent):store.verify(a)
        assert (store.blobs/'.partial-leftover').exists() and (store.blobs/'unknown.txt').exists()
        assert not store.db.in_transaction
    finally:store.close()


@pytest.mark.parametrize('status',['pending','running'])
def test_reclaim_refuses_active_or_interrupted_execution(tmp_path,status):
    store=Store(tmp_path)
    try:
        orphan=blob(store,b'1\n')
        with store.db:store.db.execute('INSERT INTO runs(id,status) VALUES(?,?)',('r',status))
        with pytest.raises(PipelineError,match='pending or running'):reclaim(store,apply=True,offline_confirm=True)
        assert store.path(orphan.digest).exists() and not store.db.in_transaction
    finally:store.close()


def test_reclamation_rejects_missing_refs_and_invalid_lineage(tmp_path):
    store=Store(tmp_path)
    try:
        orphan=blob(store,b'1\n')
        with store.db:store.db.execute("INSERT INTO nodes(run,id,status,sources) VALUES('r','n','completed',?)",(canonical(['a'*64]),))
        assert storage_report(store)['missing_reference_count']==1
        with pytest.raises(PipelineError,match='Missing references'):reclaim(store,apply=True,offline_confirm=True)
        with store.db:store.db.execute("UPDATE nodes SET sources='{}'")
        with pytest.raises(PipelineError,match='Invalid lineage'):reclaim(store,apply=True,offline_confirm=True)
        assert store.path(orphan.digest).exists()
    finally:store.close()


def test_reclamation_verifies_all_candidates_before_removal(tmp_path):
    store=Store(tmp_path)
    try:
        first=blob(store,b'1\n'); second=blob(store,b'2\n')
        path=store.path(second.digest); path.write_bytes(b'3\n');os.utime(path,(time.time()-100000,)*2)
        with pytest.raises(PipelineError,match='Corrupt orphan'):reclaim(store,apply=True,offline_confirm=True)
        assert store.path(first.digest).exists() and path.exists()
    finally:store.close()


def test_reclamation_refuses_unsafe_files_and_alternate_cache(tmp_path):
    store=Store(tmp_path)
    try:
        a=blob(store,b'1\n'); external=tmp_path/'link-target';external.write_bytes(b'outside')
        (tmp_path/'storage.json').write_text('{"cache":"ram"}')
        with pytest.raises(PipelineError,match='cache inventory'):reclaim(store,apply=True,offline_confirm=True)
        (tmp_path/'storage.json').unlink()
        try:os.link(external,store.blobs/('b'*64))
        except OSError:pytest.skip('Hardlinks unavailable')
        assert storage_report(store)['blob_storage']['unsafe']['files']==1
        with pytest.raises(PipelineError,match='unsafe blob'):reclaim(store,apply=True,offline_confirm=True)
        assert store.path(a.digest).exists() and external.read_bytes()==b'outside'
    finally:store.close()


def test_reclamation_limits_and_no_journal_initialisation(tmp_path):
    from agentic_pipeline.cli import main
    assert main(['--root',str(tmp_path),'--allow-outdated-runtime','storage','report'])==2
    assert not (tmp_path/'.pipeline').exists()
    store=Store(tmp_path)
    try:
        for i in range(3):blob(store,f'{i}\n'.encode())
        assert reclaim(store,limit=1,apply=True,offline_confirm=True)['removed_count']==1
        assert storage_report(store)['eligible_count']==2
        for age in (0,-1,86399):
            with pytest.raises(PipelineError):reclaim(store,min_age=age,apply=True,offline_confirm=True)
    finally:store.close()


async def collect(ctx, kind, cfg, records):
    async def generate():
        for row in records:yield row
    return [row async for row in transform(ctx,generate(),cfg,kind)]


def test_processors_preserve_exact_canonical_semantics(tmp_path):
    ctx=SimpleNamespace(store=SimpleNamespace(home=tmp_path),limits=Limits())
    rows=[{'key':True},{'key':1},{'key':1.0},{'key':{'b':2,'a':1}},{'key':{'a':1,'b':2}},{'key':1}]
    assert asyncio.run(collect(ctx,'filter',{'field':'key','equals':1},rows))==[rows[1],rows[5]]
    result=asyncio.run(collect(ctx,'deduplicate',{'fields':['key']},rows))
    assert list(map(canonical,result))==list(map(canonical,rows[:4]))
    assert not list(tmp_path.iterdir())
    docs=[{'text':'needle','id':i} for i in range(5)]
    assert [x['record'] for x in asyncio.run(collect(ctx,'retrieve',{'query':'needle','limit':2},docs))]==docs[:2]


def test_deduplication_setup_failure_removes_temp_file(tmp_path,monkeypatch):
    from agentic_pipeline.processing import transforms as processors
    ctx=SimpleNamespace(store=SimpleNamespace(home=tmp_path),limits=Limits())
    def failed(db):raise OSError('synthetic setup failure')
    monkeypatch.setattr(processors,'defensive_sqlite',failed)
    with pytest.raises(OSError):asyncio.run(collect(ctx,'deduplicate',{},[1,2]))
    assert not list(tmp_path.iterdir())
