"""Adversarial regression tests for the security-only release.

Tests deliberately use the installed (outdated) interpreter in isolated temp
workspaces and controlled loopback services, never production data.
"""
import base64
import http.client
import json
import os
import socket
import sqlite3
import stat
import threading
from unittest.mock import patch

import pytest

from agentic_pipeline import runtime_security
from agentic_pipeline.cli import main
from agentic_pipeline.contracts import PipelineError
from agentic_pipeline.providers import Model, OpenAICompatible
from agentic_pipeline.security import csv_safe, defensive_sqlite, safe_path
from agentic_pipeline.storage import Store
from agentic_pipeline.web_api import StudioServer


def test_runtime_check_blocks_before_workspace_creation(tmp_path, capsys):
    root=tmp_path/'new'
    with patch.object(runtime_security,'report',return_value={'meets_reviewed_floors':False,'checks':[]}):
        assert main(['--root',str(root),'setup'])==3
        assert not root.exists()
        assert 'blocked execution' in capsys.readouterr().err
        assert main(['security-check'])==3
        assert main(['--root',str(root),'--allow-outdated-runtime','setup'])==0
        assert root.is_dir()
        assert 'WARNING' in capsys.readouterr().err


def test_runtime_floor_pass_path(tmp_path):
    with patch.object(runtime_security,'report',return_value={'meets_reviewed_floors':True,'checks':[]}):
        assert main(['security-check'])==0
        assert main(['--root',str(tmp_path),'setup'])==0


def test_runtime_report_real_versions():
    result=runtime_security.report()
    assert {row['name'] for row in result['checks']}=={'CPython','SQLite','Expat','TLS'}
    assert result['review_date']=='2026-12-02'
    assert result['meets_reviewed_floors']==all(c['status']=='meets_reviewed_floor' for c in result['checks'])


@pytest.mark.parametrize('path',['.npmrc','.netrc','.envrc','.git-credentials','input/credentials.json','input/.kube/config','input/a.kdbx','input/COM¹.txt','input/CONIN$','input/a\x7f.txt','input/a?.txt','input/a|b.txt'])
def test_sensitive_and_reserved_paths(tmp_path,path):
    with pytest.raises(PipelineError): safe_path(tmp_path,path)


@pytest.mark.parametrize('value',['\ufeff=1','\u200b+1','\u3000＠test','＝1','\v-1','\tplain'])
def test_spreadsheet_formula_normalisation(value):
    assert csv_safe(value)=="'"+value


def test_ordinary_csv_data_unchanged():
    assert csv_safe('ordinary text')=='ordinary text'
    assert csv_safe(-1)==-1


@pytest.mark.skipif(os.name!='posix',reason='POSIX file modes')
def test_existing_journal_and_directories_become_private(tmp_path):
    home=tmp_path/'.pipeline'; home.mkdir(mode=0o755)
    blobs=home/'blobs';blobs.mkdir(mode=0o755)
    db=home/'runs.sqlite';sqlite3.connect(db).close();db.chmod(0o644)
    store=Store(tmp_path)
    try:
        assert stat.S_IMODE(home.stat().st_mode)==0o700
        assert stat.S_IMODE(blobs.stat().st_mode)==0o700
        assert stat.S_IMODE(db.stat().st_mode)==0o600
        assert store.db.getconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE)
        assert not store.db.getconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION)
        with store.ownership('a'*32): assert stat.S_IMODE((home/('a'*32+'.lock')).stat().st_mode)==0o600
    finally: store.close()


def test_lock_symlink_does_not_modify_target(tmp_path):
    store=Store(tmp_path)
    target=tmp_path/'target';target.write_text('unchanged')
    (store.home/('a'*32+'.lock')).symlink_to(target)
    try:
        with pytest.raises(PipelineError):
            with store.ownership('a'*32): pass
        assert target.read_text()=='unchanged'
    finally:store.close()


def test_untrusted_sqlite_settings():
    db=sqlite3.connect(':memory:')
    try:
        defensive_sqlite(db,untrusted=True)
        assert db.getconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE)
        assert db.execute('PRAGMA trusted_schema').fetchone()[0]==0
        assert db.execute('PRAGMA query_only').fetchone()[0]==1
        assert db.getlimit(sqlite3.SQLITE_LIMIT_ATTACHED)==0
        with pytest.raises(sqlite3.DatabaseError): db.execute('CREATE TABLE test(x)')
    finally: db.close()


@pytest.mark.parametrize('url',['http://127.0.0.1/\x00bad','http://127.0.0.1/a\\b','https://224.0.0.1/v1','http://localhost:1234/v1'])
def test_bad_provider_url(url):
    with pytest.raises(PipelineError): Model.parse({'base_url':url,'model':'x','external':url.startswith('https:')})


def test_credential_header_injection_rejected_before_network():
    model=Model.parse({'base_url':'http://127.0.0.1:1234/v1','model':'x','key_env':'TEST_SECRET'})
    with patch.dict(os.environ,{'TEST_SECRET':'secret\r\nInvalid: value'}),patch('urllib.request.build_opener',side_effect=AssertionError('must not connect')):
        with pytest.raises(PipelineError,match='credential format'): OpenAICompatible(model)._request('/models')


@pytest.fixture
def server(tmp_path):
    s=StudioServer(tmp_path);thread=threading.Thread(target=s.serve_forever,daemon=True);thread.start()
    try:yield s
    finally:s.shutdown();s.server_close();thread.join()


def request(server,method,path,body=None,extra=None):
    headers={'Authorization':'Bearer '+server.token,'Origin':server.origin}
    if body is not None: headers['Content-Type']='application/json'
    headers.update(extra or {})
    c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
    try:
        c.request(method,path,body=json.dumps(body) if body is not None else None,headers=headers)
        r=c.getresponse();raw=r.read();return r.status,dict(r.getheaders()),json.loads(raw) if 'application/json' in r.getheader('Content-Type','') else raw
    finally:c.close()


def test_response_security_headers_and_no_version_disclosure(server):
    status,headers,_=request(server,'GET','/')
    assert status==200 and headers['Server']=='PipelineStudio'
    assert headers['Cross-Origin-Resource-Policy']=='same-origin'
    assert headers['Cache-Control']=='no-store'
    assert headers['Connection']=='close'
    assert headers['Permissions-Policy']=='camera=(), microphone=(), geolocation=()'
    assert 'frame-ancestors \'none\'' in headers['Content-Security-Policy']


def test_fetch_metadata_cross_site_rejected(server):
    assert request(server,'GET','/api/v1/nodes',extra={'Sec-Fetch-Site':'cross-site'})[0]==403
    assert request(server,'POST','/api/v1/worker',{'enabled':True},extra={'Sec-Fetch-Site':'same-site'})[0]==403
    assert not server.service.status()['worker']


@pytest.mark.parametrize('filename',['credentials.json','.env.json','../a.json','folder/a.json','COM¹.txt'])
def test_browser_import_cannot_bypass_filename_policy(server,filename):
    assert request(server,'POST','/api/v1/import',{'name':filename,'content':'e30='})[0]==400


def test_browser_import_private_file(server):
    status,_,result=request(server,'POST','/api/v1/import',{'name':'example.txt','content':base64.b64encode(b'local test').decode()})
    assert status==200
    p=server.service.root/result['path']
    assert p.read_bytes()==b'local test'
    if os.name=='posix': assert stat.S_IMODE(p.stat().st_mode)==0o600


@pytest.mark.parametrize('framing',['Transfer-Encoding: chunked\r\n','Content-Length: +2\r\n','Content-Length: 2\r\nContent-Length: 2\r\n','Content-Length: 2\r\nContent-Type: application/json\r\n','Content-Length: 2\r\nExpect: 100-continue\r\n'])
def test_ambiguous_request_framing_rejected(server,framing):
    # Controlled loopback request to the application under test only.
    raw=('POST /api/v1/worker HTTP/1.1\r\nHost: '+server.origin.removeprefix('http://')+'\r\nAuthorization: Bearer '+server.token+'\r\nOrigin: '+server.origin+'\r\nContent-Type: application/json\r\n'+framing+'\r\n{}').encode()
    with socket.create_connection(('127.0.0.1',server.server_port),timeout=5) as sock:
        sock.sendall(raw);data=sock.recv(4096)
    assert b' 400 ' in data.split(b'\r\n',1)[0]
    assert not server.service.status()['worker']


def test_sqlite_ingestion_rejects_generated_columns(tmp_path):
    import asyncio
    from agentic_pipeline import Engine, Pipeline
    db=sqlite3.connect(tmp_path/'source.sqlite')
    db.execute('CREATE TABLE records(value TEXT, generated TEXT GENERATED ALWAYS AS (upper(value)) VIRTUAL)')
    db.execute("INSERT INTO records(value) VALUES('example')");db.commit();db.close()
    engine=Engine(tmp_path)
    try:
        p=Pipeline.parse({'id':'read','nodes':[{'id':'load','kind':'input','config':{'path':'source.sqlite'}}]})
        result=asyncio.run(engine.run(p))
        assert result['status']=='failed'
    finally:engine.close()
