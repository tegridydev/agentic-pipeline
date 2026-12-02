"""Targeted stabilisation and validation regressions; no live providers."""
import asyncio
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import pytest
from agentic_pipeline import Engine, Pipeline, PipelineError
from agentic_pipeline.bootstrap import _install_lock
from agentic_pipeline.errors import error_detail
from agentic_pipeline.contracts import Denied
from agentic_pipeline.asset_integrity import check_assets
from agentic_pipeline.automation import Automations

ROOT=Path(__file__).resolve().parents[1]


def test_install_lock_refuses_concurrent_owner_and_releases(tmp_path):
    with _install_lock(tmp_path):
        with pytest.raises(PipelineError,match='in progress'):
            with _install_lock(tmp_path): pass
    with _install_lock(tmp_path): pass


def test_error_diagnostics_no_sensitive_exception_text():
    detail=error_detail(Denied('api-secret-password'))
    assert detail['code']=='PERMISSION_DENIED' and 'api-secret-password' not in json.dumps(detail)
    assert error_detail(TimeoutError('secret'))['code']=='EXECUTION_TIMEOUT'


def test_assets_receipt_detects_changes(tmp_path):
    import shutil
    assets=tmp_path/'assets';shutil.copytree(ROOT/'src/agentic_pipeline/web',assets)
    manifest=ROOT/'frontend/assets-manifest.json'
    assert check_assets(assets,manifest)['passed']
    with (assets/'app.js').open('a') as stream:stream.write('// changed')
    assert not check_assets(assets,manifest)['passed']


def test_automation_reconciles_job_status_without_replay(tmp_path):
    p=Pipeline.parse({'id':'test','nodes':[{'id':'load','kind':'input','config':{'format':'inline','records':[{'x':1}]}}]})
    a=Automations(tmp_path)
    try:
        a.add('job',p,now=0);a.enable('job',True)
        with a.db:a.db.execute("INSERT INTO automation_attempts VALUES('x','job',NULL,0,'running',NULL)")
        a.tick(1)
        assert a.list()[0]['last_status']=='interrupted'
        assert a.attempts()[0]['status']=='interrupted' and len(a.attempts())==1
    finally:a.close()


def test_resume_rejected_before_mutating_other_run(tmp_path):
    e=Engine(tmp_path)
    try:
        e._active=True
        with pytest.raises(PipelineError,match='already executing'):
            asyncio.run(e.resume('0'*32))
    finally:e._active=False;e.close()


def test_reference_workflows():
    result=subprocess.run([sys.executable,str(ROOT/'examples/reference/runner.py')],capture_output=True,text=True,timeout=60)
    assert result.returncode==0,result.stdout+result.stderr
    rows=json.loads(result.stdout)['results'];assert len(rows)==10
    assert all(row['status']=='passed' for row in rows)
    assert all(not row['real_llm'] for row in rows)


def test_release_reproducibility_and_integrity(tmp_path):
    spec=importlib.util.spec_from_file_location('release',ROOT/'tools/build_release.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    first=tmp_path/'a.zip';second=tmp_path/'b.zip'
    assert module.build(ROOT,first)==module.build(ROOT,second)
    assert first.read_bytes()==second.read_bytes()
    assert module.verify(first)['verified']
    import zipfile
    with zipfile.ZipFile(first,'a') as archive:archive.writestr('unexpected.txt','unexpected')
    with pytest.raises(ValueError):module.verify(first)


def test_atomic_artifact_failure_leaves_no_published_blob(tmp_path):
    from agentic_pipeline import Limits
    e=Engine(tmp_path)
    async def broken():
        yield {'record':1}
        raise OSError('synthetic disk failure')
    try:
        with pytest.raises(OSError):asyncio.run(e.store.put(broken(),Limits()))
        assert not list(e.store.blobs.iterdir())
    finally:e.close()


def test_paired_benchmark_checks_engine_and_direct_equivalence(tmp_path):
    spec=importlib.util.spec_from_file_location('compare_models',ROOT/'benchmarks/compare_models.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    case=next(module.cases())
    class Fixture:
        calls=0
        async def chat(self,messages,*,tools,schema,max_tokens):
            self.calls+=1
            assert messages==module.messages(case) and schema==case.schema and not tools and max_tokens==512
            return {'message':{'content':json.dumps(case.expected)},'usage':{'completion_tokens':3}}
    provider=Fixture();e=Engine(tmp_path,providers={'fixture':provider})
    try:
        direct=asyncio.run(module.direct(provider,case))
        result=asyncio.run(module.orchestrated(e,'fixture',case,0))
        assert direct['correct'] and result['correct'] and direct['requests']==result['requests']==1
        assert result['usage']=={'completion_tokens':3}
    finally:e.close()


def test_offline_guard_refuses_nonloopback_before_socket_connection():
    script='''import sys,socket
sys.path.insert(0,sys.argv[1])
from runner import deny_nonlocal_network
deny_nonlocal_network()
try:
    with socket.socket() as s: s.connect(('192.0.2.1',80))
except PermissionError: sys.exit(0)
sys.exit(1)
'''
    result=subprocess.run([sys.executable,'-c',script,str(ROOT/'examples/reference')],timeout=10)
    assert result.returncode==0
