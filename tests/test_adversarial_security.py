"""Security regression tests: synthetic local fixtures, no remote attacks."""
import asyncio
import io
import json
import socket
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from agentic_pipeline.contracts import PipelineError
from agentic_pipeline.providers import Model, public_ip
from agentic_pipeline.security import safe_path
from agentic_pipeline.local_ai import capability_probe
from agentic_pipeline.audit import audit
from agentic_pipeline.workspace_backup import restore
from test_security_boundaries import server, request

@pytest.mark.parametrize('address',['127.0.0.1','10.1.2.3','169.254.169.254','::ffff:127.0.0.1','::ffff:10.0.0.1','ff02::1','fe80::1%1','2002:7f00:1::1','64:ff9b::7f00:1','2001::1'])
def test_non_public_and_transition_addresses(address):
    assert not public_ip(address)

@pytest.mark.parametrize('address',['8.8.8.8','2606:4700:4700::1111'])
def test_public_addresses(address):
    assert public_ip(address)

@pytest.mark.parametrize('model',['qwen:cloud','cloud/model','model-cloud','bad\nmodel','bad\ud800model','a'*257])
def test_invalid_local_model_identifier(model):
    with pytest.raises(PipelineError): Model.parse({'base_url':'http://127.0.0.1:11434/v1','model':model})

@pytest.mark.parametrize('path',['input/terraform.tfstate','input/.vault-token','input/.terraform/data.json','input/secret.ppk','input/.pypi-token','input/file.tfvars'])
def test_extra_sensitive_paths(tmp_path,path):
    with pytest.raises(PipelineError): safe_path(tmp_path,path)

@pytest.mark.parametrize('content,expected',[('{"ok":1}',False),('{"ok":true}',True),('{"ok":true,"extra":0}',False)])
def test_probe_json_type_strict(content,expected):
    class Fixture:
        async def chat(self,*args,**kwargs): return {'message':{'content':content}}
    with patch('agentic_pipeline.local_ai.make_provider',return_value=Fixture()):
        assert asyncio.run(capability_probe(Model('http://127.0.0.1:1','fixture'),'json'))['passed'] is expected

@pytest.mark.parametrize('arg,expected',[('7.0',False),('7',True),('true',False)])
def test_probe_tool_argument_type_strict(arg,expected):
    class Fixture:
        async def chat(self,*args,**kwargs): return {'message':{'tool_calls':[{'function':{'name':'probe','arguments':'{"value":'+arg+'}'}}]}}
    with patch('agentic_pipeline.local_ai.make_provider',return_value=Fixture()):
        assert asyncio.run(capability_probe(Model('http://127.0.0.1:1','fixture'),'tool'))['passed'] is expected

@pytest.mark.parametrize('header',['Bad Header: x\r\n','X-Example: a\r\n folded\r\n','X-Example: a\x00b\r\n'])
def test_malformed_http_headers(server,header):
    raw=('GET /api/v1/nodes HTTP/1.1\r\nHost: '+server.origin.removeprefix('http://')+'\r\nAuthorization: Bearer '+server.token+'\r\n'+header+'\r\n').encode()
    with socket.create_connection(('127.0.0.1',server.server_port),timeout=5) as s:
        s.sendall(raw); response=s.recv(4096)
    assert b' 400 ' in response.split(b'\r\n',1)[0]

def test_double_slash_request_target_rejected(server):
    assert request(server,'GET','//api/v1/nodes')[0]==400

@pytest.mark.parametrize('row',[None,{'vulns':None},{'vulns':[{}]},{'unexpected':'error'},{'next_page_token':'abc'}])
def test_invalid_osv_not_treated_as_clean(row):
    fixture=SimpleNamespace(metadata={'Name':'fixture'},version='1.0')
    opener=SimpleNamespace(open=lambda *a,**k:io.BytesIO(json.dumps({'results':[row]}).encode()))
    with patch('agentic_pipeline.audit.metadata.distributions',return_value=[fixture]),patch('agentic_pipeline.audit.urllib.request.build_opener',return_value=opener):
        assert audit(True)['live_vulnerability_database']=='unavailable or incomplete'

@pytest.mark.parametrize('entry',[{'size':True,'sha256':'a'*64},{'size':-1,'sha256':'a'*64},{'size':0,'sha256':'bad'},{'size':2**63,'sha256':'a'*64},{'size':0,'sha256':'a'*64,'extra':1}])
def test_restore_invalid_manifest_metadata(tmp_path,entry):
    snap=tmp_path/'snapshot';snap.mkdir();(snap/'snapshot.json').write_text(json.dumps({'version':1,'files':{'.pipeline/runs.sqlite':entry}}))
    with pytest.raises(PipelineError):restore(snap,tmp_path/'restored')
    assert not (tmp_path/'restored').exists()

def test_restore_case_collision(tmp_path):
    snap=tmp_path/'snapshot';snap.mkdir();entry={'size':0,'sha256':'a'*64}
    (snap/'snapshot.json').write_text(json.dumps({'version':1,'files':{'.pipeline/runs.sqlite':entry,'input/A.csv':entry,'input/a.csv':entry}}))
    with pytest.raises(PipelineError,match='colliding'):restore(snap,tmp_path/'restored')

def test_restore_file_directory_collision(tmp_path):
    snap=tmp_path/'snapshot';snap.mkdir();entry={'size':0,'sha256':'a'*64}
    (snap/'snapshot.json').write_text(json.dumps({'version':1,'files':{'.pipeline/runs.sqlite':entry,'input/a':entry,'input/a/b':entry}}))
    with pytest.raises(PipelineError,match='collision'):restore(snap,tmp_path/'restored')

@pytest.mark.parametrize('version,release,allowed',[
    ((3,0,0,99,0),'OpenSSL 3.0.99',False),
    ((3,5,0,9,0),'OpenSSL 3.5.9',False),
    ((3,5,0,10,0),'OpenSSL 3.5.10 1 Dec 2026',True),
    ((3,5,0,11,0),'OpenSSL 3.5.11',True),
    ((4,0,0,3,0),'OpenSSL 4.0.3',False),
    ((4,0,0,4,0),'OpenSSL 4.0.4',True),
    ((4,1,0,0,0),'OpenSSL 4.1.0',False),
    ((4,1,0,1,0),'OpenSSL 4.1.1',True),
    ((3,5,10,0,0),'OpenSSL 3.5.10',False),
    ((3,5,0,9,0),'OpenSSL 3.5.10',False),
    ((3,5,0,10,0),'OpenSSL 3.5.10-dev',False),
    ((3,5,0,10,0),'OpenSSL 3.5.10-beta1',False),
    ((3,5,0,10,1),'OpenSSL 3.5.10',False),
    ((3,5,0,10,0),'LibreSSL 3.5.10',False),
    ((3,6,0,99,0),'OpenSSL 3.6.99',False),
])
def test_tls_supported_upstream_branch(version,release,allowed):
    from agentic_pipeline.runtime_security import report
    with patch('agentic_pipeline.runtime_security.ssl.OPENSSL_VERSION_INFO',version),patch('agentic_pipeline.runtime_security.ssl.OPENSSL_VERSION',release):
        tls=next(x for x in report()['checks'] if x['name']=='TLS')
        assert (tls['status']=='meets_reviewed_floor') is allowed
