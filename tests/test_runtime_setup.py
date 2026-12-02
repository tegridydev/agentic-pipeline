"""Offline tests for the reviewed runtime bootstrap and expanded security checks."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
from unittest.mock import patch
import pytest
from agentic_pipeline import bootstrap as b, preflight as p
from agentic_pipeline.cli import main
from agentic_pipeline.contracts import PipelineError


def make_archive(path, entries):
    with tarfile.open(path,'w:gz') as tar:
        for name, kind, data in entries:
            member=tarfile.TarInfo(name)
            if kind=='file':
                member.size=len(data); member.mode=0o755
                tar.addfile(member,io.BytesIO(data))
            else:
                member.type=tarfile.SYMTYPE; member.linkname=data; tar.addfile(member)
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize('system,arch,target', [('Linux','x86_64','x86_64-unknown-linux-gnu'),('Linux','aarch64','aarch64-unknown-linux-gnu'),('Darwin','arm64','aarch64-apple-darwin'),('Darwin','x86_64','x86_64-apple-darwin'),('Windows','AMD64','x86_64-pc-windows-msvc'),('Windows','ARM64','aarch64-pc-windows-msvc')])
def test_platform_plans(system,arch,target):
    with patch.object(b.platform,'system',return_value=system),patch.object(b.platform,'machine',return_value=arch),patch.object(b.platform,'libc_ver',return_value=('glibc','2.40')):
        info=b.plan(); assert target+'-install_only.tar.gz' in info['url']; assert len(info['sha256'])==64
        assert info['url'].startswith(b.BASE)


def test_no_implicit_approval(tmp_path):
    with pytest.raises(PipelineError,match='approval'): b.install(checkout=tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('name,kind,data', [('python/../../outside','file',b'x'),('/python/escape','file',b'x'),('other/escape','file',b'x'),('python/bin/link','link','../../outside'),('python/bin/link','link','/etc/passwd'),('python/bin/a\\b','file',b'x')])
def test_archive_rejects_unsafe_entries(tmp_path,name,kind,data):
    archive=tmp_path/'a.tar.gz'; target=tmp_path/'payload';target.mkdir()
    digest=make_archive(archive,[(name,kind,data)])
    with pytest.raises(PipelineError): b.extract_verified(archive,target,digest)
    assert not (tmp_path/'outside').exists()


def test_verified_relative_link_and_hash(tmp_path):
    archive=tmp_path/'a.tar.gz'; target=tmp_path/'payload';target.mkdir()
    digest=make_archive(archive,[('python/bin/python3.14','file',b'fixture'),('python/bin/python3','link','python3.14')])
    with pytest.raises(PipelineError,match='SHA256'): b.extract_verified(archive,target,'0'*64)
    assert not list(target.iterdir())
    b.extract_verified(archive,target,digest)
    assert (target/'python/bin/python3').read_bytes()==b'fixture'


def test_install_publish_and_reuse(tmp_path, monkeypatch):
    archive=tmp_path/'fixture.tar.gz'; digest=make_archive(archive,[('python/bin/python3','file',b'fixture')])
    info={'sha256':digest,'url':'fixture','location':'.agentic-runtime/'+digest}
    monkeypatch.setattr(b,'plan',lambda:info)
    monkeypatch.setattr(b,'_download',lambda i,d:d.write_bytes(archive.read_bytes()))
    monkeypatch.setattr(b,'_probe',lambda path:{'meets_reviewed_floors':True,'sqlite_capability':True})
    monkeypatch.setattr(b.platform,'system',lambda:'Linux')
    executable=b.install(approved=True,checkout=tmp_path)
    assert executable.read_bytes()==b'fixture'; assert b.installed(tmp_path)==executable
    assert not list((tmp_path/'.agentic-runtime').glob('install-*'))
    (executable.parents[2]/'receipt.json').write_text('{}')
    with pytest.raises(PipelineError,match='receipt'): b.installed(tmp_path)


def test_failed_probe_never_publishes(tmp_path,monkeypatch):
    archive=tmp_path/'fixture.tar.gz'; digest=make_archive(archive,[('python/bin/python3','file',b'fixture')])
    monkeypatch.setattr(b,'plan',lambda:{'sha256':digest,'url':'fixture'})
    monkeypatch.setattr(b,'_download',lambda i,d:d.write_bytes(archive.read_bytes()))
    def fail(_): raise PipelineError('probe failed')
    monkeypatch.setattr(b,'_probe',fail);monkeypatch.setattr(b.platform,'system',lambda:'Linux')
    with pytest.raises(PipelineError,match='probe failed'): b.install(approved=True,checkout=tmp_path)
    assert {p.name for p in (tmp_path/'.agentic-runtime').iterdir()} == {'install.lock'}


def test_download_hash_mismatch(tmp_path):
    class Response(io.BytesIO): headers={'Content-Length':'4'}
    with patch('agentic_pipeline.managed_ai._open',return_value=Response(b'test')):
        with pytest.raises(PipelineError,match='SHA256'): b._download({'url':'fixture','sha256':'0'*64},tmp_path/'archive')


def test_preflight_offline_no_network(tmp_path,monkeypatch):
    monkeypatch.setattr(p,'_json',lambda *args:pytest.fail('offline network call'))
    report=p.preflight(tmp_path)
    assert report['advisories']['status']=='not queried'; assert report['online_requested'] is False
    assert not report['dependency_coverage_complete']
    assert all(c['passed'] for c in report['manifests']['checks'])
    assert not report['source_heuristics']['findings']


@pytest.mark.parametrize('response',[{}, {'results':[]},{'results':[{'vulns':None}]},{'results':[{'next_page_token':'x'}]},{'results':[{'vulns':[{'id':''}]}]}])
def test_advisories_fail_incomplete(response,monkeypatch):
    monkeypatch.setattr(p,'_json',lambda *args:response)
    result=p.advisory_scan([{'ecosystem':'npm','name':'typescript','version':'7.0.2'}]); assert result['status']=='unavailable or incomplete'


def test_advisory_findings_and_dedup(monkeypatch):
    seen=[]
    def query(url,payload):
        seen.extend(payload['queries']);return {'results':[{'vulns':[{'id':'TEST-ONLY'}]}]}
    monkeypatch.setattr(p,'_json',query)
    row={'ecosystem':'npm','name':'typescript','version':'7.0.2'}
    result=p.advisory_scan([row,row]); assert result['checked']==1;assert len(seen)==1; assert result['findings']==[{**row,'id':'TEST-ONLY'}]


def test_unsafe_source_patterns_detected(tmp_path):
    src=tmp_path/'src/agentic_pipeline';src.mkdir(parents=True)
    (src/'bad.py').write_text('eval("x")\nsubprocess.run("x", shell=True)\n')
    assert len(p.source_scan(tmp_path)['findings'])==2


def test_runtime_plan_command_never_installs(monkeypatch,capsys):
    monkeypatch.setattr(b,'install',lambda **kwargs:pytest.fail('install invoked'))
    assert main(['runtime-setup','--plan'])==0; assert json.loads(capsys.readouterr().out)['version']==b.PYTHON


def test_runtime_inventory_detects_tamper(tmp_path):
    base=tmp_path/'python';base.mkdir(); file=base/'sample';file.write_bytes(b'one')
    previous=b._file_inventory(tmp_path)
    file.write_bytes(b'two'); assert b._file_inventory(tmp_path)!=previous
    (base/'unexpected').write_bytes(b'new'); assert 'python/unexpected' in b._file_inventory(tmp_path)


def test_runtime_inventory_refuses_external_link(tmp_path):
    base=tmp_path/'python';base.mkdir(); (base/'outside').symlink_to(tmp_path/'other')
    with pytest.raises(PipelineError,match='escapes'): b._file_inventory(tmp_path)


def test_runtime_cache_excluded_from_ingestion(tmp_path):
    from agentic_pipeline.security import safe_path
    with pytest.raises(PipelineError,match='Sensitive'): safe_path(tmp_path,'.agentic-runtime/payload/python')


def test_freshness_matches_not_version_order(monkeypatch):
    responses = {
        'https://pypi.org/pypi/psycopg/json': {'info': {'version': '3.3.9'}},
        'https://registry.npmjs.org/typescript/latest': {'version': '7.1.0'},
        'https://api.github.com/repos/astral-sh/uv/releases/latest': {'tag_name': '0.13.10'},
        'https://api.github.com/repos/ollama/ollama/releases/latest': {'tag_name': 'v0.40.19'},
        'https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest': {'tag_name': '20261201'},
    }
    seen = []

    def reply(url):
        # Match the full endpoint; a lookalike host or unexpected path must fail.
        assert url in responses, f'Unexpected freshness endpoint: {url!r}'
        seen.append(url)
        return responses[url]
    monkeypatch.setattr(p,'_json',reply)
    rows=p.freshness([{'ecosystem':'PyPI','name':'psycopg','version':'3.3.9','scope':'optional reviewed candidate'}, {'ecosystem':'npm','name':'typescript','version':'7.0.2','scope':'development direct'}],'0.10.0')
    assert rows[0]['status']=='matches published latest'
    assert rows[1]['status'].startswith('different')
    assert any(r['name']=='Python standalone build pin' and r['status']=='matches published latest' for r in rows)
    assert sorted(seen) == sorted(responses)


def test_actual_child_interpreter_probe():
    from agentic_pipeline.runtime_security import report
    from agentic_pipeline.setup import sqlite_capability
    if report()['meets_reviewed_floors'] and sqlite_capability():
        assert b._probe(Path(sys.executable))['meets_reviewed_floors']
    else:
        with pytest.raises(PipelineError,match='probe|security|capability'):
            b._probe(Path(sys.executable))


def test_published_managed_runtime_policy(monkeypatch):
    """Reproduce the reported release with CPython's real tuple layout."""
    from collections import namedtuple
    from agentic_pipeline import runtime_security as r
    Version = namedtuple('Version','major minor micro releaselevel serial')
    # Scope mocks to the report; do not mutate shared sys.version_info.
    from types import SimpleNamespace
    monkeypatch.setattr(r,'sys',SimpleNamespace(version_info=Version(3,14,10,'final',0),executable='fixture'))
    monkeypatch.setattr(r,'platform',SimpleNamespace(python_version=lambda:'3.14.10',python_implementation=lambda:'CPython'))
    monkeypatch.setattr(r,'sqlite3',SimpleNamespace(sqlite_version='3.54.1',sqlite_version_info=(3,54,1)))
    monkeypatch.setattr(r,'expat',SimpleNamespace(EXPAT_VERSION='expat_2.11.0',version_info=(2,11,0)))
    monkeypatch.setattr(r,'ssl',SimpleNamespace(OPENSSL_VERSION='OpenSSL 3.5.10 1 Dec 2026',OPENSSL_VERSION_INFO=(3,5,0,10,0)))
    result=r.report()
    assert result['meets_reviewed_floors']
    assert all(row['status']=='meets_reviewed_floor' for row in result['checks'])


def _probe_fixture():
    from agentic_pipeline.runtime_security import report
    result=report()
    for row in result['checks']:
        row['status']='meets_reviewed_floor'
    result.update(meets_reviewed_floors=True,sqlite_capability=True,sqlite_details={'passed':True,'detail':'OK'})
    return result


def test_probe_accepts_complete_success(monkeypatch):
    from types import SimpleNamespace
    result=_probe_fixture()
    monkeypatch.setattr(b.subprocess,'run',lambda *a,**kw:SimpleNamespace(stdout=json.dumps(result)))
    assert b._probe(Path('python'))==result


def test_probe_explains_native_and_sqlite_failure(monkeypatch):
    from types import SimpleNamespace
    result=_probe_fixture()
    tls=next(row for row in result['checks'] if row['name']=='TLS')
    tls.update(status='upgrade_or_vendor_review_required',current='OpenSSL 3.5.9')
    result.update(meets_reviewed_floors=False,sqlite_capability=False,sqlite_details={'passed':False,'detail':'OperationalError: missing JSON index'})
    monkeypatch.setattr(b.subprocess,'run',lambda *a,**kw:SimpleNamespace(stdout=json.dumps(result)))
    with pytest.raises(PipelineError) as caught: b._probe(Path('python'))
    assert 'TLS: detected OpenSSL 3.5.9; required' in str(caught.value)
    assert 'SQLite capability: OperationalError: missing JSON index' in str(caught.value)


@pytest.mark.parametrize('change',[{'checks':[]},{'meets_reviewed_floors':'true'},{'sqlite_capability':1},{'sqlite_details':{'passed':False,'detail':'no'}}])
def test_probe_rejects_incomplete_or_inconsistent_report(monkeypatch,change):
    from types import SimpleNamespace
    result=_probe_fixture();result.update(change)
    monkeypatch.setattr(b.subprocess,'run',lambda *a,**kw:SimpleNamespace(stdout=json.dumps(result)))
    with pytest.raises(PipelineError,match='Invalid managed interpreter probe report'): b._probe(Path('python'))


def test_probe_reports_child_exit_and_sanitises_output(monkeypatch):
    def fail(*args,**kwargs):
        raise b.subprocess.CalledProcessError(1,['python'],stderr='ImportError: missing module\x1b[31m\n')
    monkeypatch.setattr(b.subprocess,'run',fail)
    with pytest.raises(PipelineError) as caught: b._probe(Path('python'))
    assert 'exited 1: ImportError: missing module' in str(caught.value)
    assert '\x1b' not in str(caught.value) and '\n' not in str(caught.value)


def test_sqlite_capability_preserves_failure_reason(monkeypatch):
    import sqlite3
    from agentic_pipeline import setup,security
    def fail(db): raise sqlite3.OperationalError('fixture defensive configuration failed')
    monkeypatch.setattr(security,'defensive_sqlite',fail)
    result=setup.sqlite_capability_report()
    assert result=={'passed':False,'detail':'OperationalError: fixture defensive configuration failed'}
    assert not setup.sqlite_capability()
