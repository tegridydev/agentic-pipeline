import hashlib
import io
import json
from pathlib import Path
import os
import socket
import stat
import sys
import tarfile
import threading
import time
import zipfile
from unittest.mock import patch

import pytest
from agentic_pipeline import managed_ai as m
from agentic_pipeline.contracts import PipelineError, Denied
from agentic_pipeline.web_api import StudioService

D = 'a' * 64
TAG = 'granite4.2:3b'

class Response(io.BytesIO):
    def __init__(self, data, headers=None):
        super().__init__(data)
        self.headers = headers or {}


def test_release_pins():
    assert m.VERSION == '0.40.19'
    assert len(m.ASSETS) == 6
    assert all(m.DIGEST.fullmatch(v[1]) for v in m.ASSETS.values())


@pytest.mark.parametrize('name', ['../escape', '/absolute', 'a/../../escape', 'a\\b', 'CON', 'x:stream', '.env', 'a/./b'])
def test_unsafe_archive_paths(tmp_path, name):
    archive = tmp_path / 'test.zip'
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr(name, b'bad')
    output = tmp_path / 'out'; output.mkdir()
    with pytest.raises(PipelineError):
        m.extract(archive, output, threading.Event())
    assert not (tmp_path / 'escape').exists()


def test_zip_symlink_and_case_collision(tmp_path):
    archive = tmp_path / 'test.zip'; out = tmp_path / 'out'; out.mkdir()
    with zipfile.ZipFile(archive, 'w') as z:
        member = zipfile.ZipInfo('link'); member.create_system = 3; member.external_attr = (stat.S_IFLNK | 0o777) << 16
        z.writestr(member, '../outside')
    with pytest.raises(Denied): m.extract(archive, out, threading.Event())
    with zipfile.ZipFile(archive, 'w') as z:
        z.writestr('A', 'one'); z.writestr('a', 'two')
    with pytest.raises(Denied): m.extract(archive, out, threading.Event())


def test_tar_regular_and_link_rejected(tmp_path):
    archive = tmp_path / 'test.tgz'; out = tmp_path / 'out'; out.mkdir()
    with tarfile.open(archive, 'w:gz') as tar:
        item = tarfile.TarInfo('./bin/ollama'); item.size=3; item.mode=0o755
        tar.addfile(item, io.BytesIO(b'abc'))
    assert m.extract(archive,out,threading.Event()) == {'bin/ollama':hashlib.sha256(b'abc').hexdigest()}
    assert (out/'bin/ollama').read_bytes()==b'abc'
    with tarfile.open(archive,'w:gz') as tar:
        item=tarfile.TarInfo('link');item.type=tarfile.SYMTYPE;item.linkname='../outside';tar.addfile(item)
    with pytest.raises(Denied):m.extract(archive,out,threading.Event())


def test_archive_expansion_limit(tmp_path,monkeypatch):
    archive=tmp_path/'a.zip';out=tmp_path/'out';out.mkdir()
    with zipfile.ZipFile(archive,'w') as z:z.writestr('a','123')
    monkeypatch.setattr(m,'MAX_EXPANDED',2)
    with pytest.raises(Denied):m.extract(archive,out,threading.Event())


def test_download_hash_and_cancel(tmp_path,monkeypatch):
    b=b'fixture'; monkeypatch.setattr(m,'_open',lambda *a,**kw:Response(b,{'Content-Length':str(len(b))}))
    path=tmp_path/'ok'; m._download('asset',hashlib.sha256(b).hexdigest(),path,threading.Event(),lambda *a:None)
    assert path.read_bytes()==b
    with pytest.raises(Denied):m._download('asset',D,tmp_path/'bad',threading.Event(),lambda *a:None)
    event=threading.Event();event.set()
    with pytest.raises(PipelineError,match='cancelled'):m._download('asset',D,tmp_path/'cancel',event,lambda *a:None)


@pytest.mark.parametrize('url',['http://github.com/a','https://github.com.evil/a','https://user@github.com/a','https://github.com:123/a','https://127.0.0.1/a'])
def test_download_destination(url):
    with pytest.raises(Denied):m._check_url(url,m.DOWNLOAD_HOSTS)


def manifest_bytes():
    return json.dumps({'schemaVersion':2,'config':{'digest':'sha256:'+D,'size':1},'layers':[{'digest':'sha256:'+D,'size':3,'mediaType':'application/vnd.ollama.image.model'}]}).encode()


def test_manifest_resolution(monkeypatch):
    b=manifest_bytes(); monkeypatch.setattr(m,'_open',lambda url,registry:Response(b,{'Docker-Content-Digest':'sha256:'+hashlib.sha256(b).hexdigest()}))
    assert m.manifest(TAG)==(hashlib.sha256(b).hexdigest(),4)
    with pytest.raises(Denied):m.manifest('https://evil/model:cloud')


def test_manifest_rejects_digest_or_remote(monkeypatch):
    b=manifest_bytes();monkeypatch.setattr(m,'_open',lambda *a,**k:Response(b,{'Docker-Content-Digest':'sha256:'+D}))
    with pytest.raises(Denied):m.manifest(TAG)
    data=json.loads(b); data['layers'][0]['urls']=['https://evil.invalid/blob']
    monkeypatch.setattr(m,'_open',lambda *a,**k:Response(json.dumps(data).encode()))
    with pytest.raises(Denied):m.manifest(TAG)


def test_policy_blocks_even_sdk(tmp_path,monkeypatch):
    monkeypatch.setattr('agentic_pipeline.runtime_security.report',lambda:{'meets_reviewed_floors':False})
    manager=m.Manager(tmp_path)
    with pytest.raises(Denied):manager.plan(TAG)
    with pytest.raises(Denied):manager.start(restart=True)
    assert not manager.home.exists()


def test_owner_lock(tmp_path):
    with m.ownership(tmp_path):
        with pytest.raises(PipelineError):
            with m.ownership(tmp_path): pass
    with m.ownership(tmp_path):pass


def test_api_requires_ack_and_plan(tmp_path,monkeypatch):
    s=StudioService(tmp_path)
    monkeypatch.setattr(m,'_policy',lambda:None)
    try:
        with pytest.raises(PipelineError):s.request('POST','/managed-ai/plan',{'tag':TAG})
        with pytest.raises(PipelineError):s.request('POST','/managed-ai/install',{'plan_id':'fake','approved':True})
        assert not s.request('GET','/managed-ai/status',{})['busy']
    finally:s.managed.close()


def _wait(manager):
    manager.thread.join(20)
    state=manager.status();assert not state['busy'], state
    return state


@pytest.mark.skipif(os.name!='posix',reason='POSIX executable fixture')
def test_real_child_setup_restart_stop_and_tamper(tmp_path,monkeypatch):
    # This executable is a synthetic HTTP fixture, NOT Ollama or a real model.
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    monkeypatch.setattr(m,'PORT',port);monkeypatch.setattr(m,'URL',f'http://127.0.0.1:{port}')
    monkeypatch.setattr(m,'_policy',lambda:None)
    monkeypatch.setattr(m,'manifest',lambda tag:(D,4))
    monkeypatch.setattr(m,'hardware',lambda root:{'ram_bytes':32*m.GIB,'workspace_free_bytes':100*m.GIB})
    from collections import namedtuple
    monkeypatch.setattr(m.shutil,'disk_usage',lambda path:namedtuple('Disk','total used free')(100*m.GIB,0,100*m.GIB))
    code=f'''#!{sys.executable}
import json, os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
assert os.environ['OLLAMA_NO_CLOUD']=='1'
assert os.environ['OLLAMA_NUM_PARALLEL']=='1'
assert 'TEST_SECRET' not in os.environ
flag=Path(os.environ['OLLAMA_MODELS'])/'fixture-installed'
class H(BaseHTTPRequestHandler):
 def do_GET(self):
  if self.path=='/api/version': self.send({{'version':'{m.VERSION}'}})
  elif self.path=='/api/tags': self.send({{'models':[{{'name':'{TAG}','size':4,'digest':'{D}'}}] if flag.exists() else []}})
  else: self.send({{}})
 def do_POST(self):
  data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
  if self.path=='/api/pull':
   flag.touch();self.send({{'status':'success'}})
  elif self.path=='/api/chat':
   if data.get('tools'): self.send({{'message':{{'content':'','tool_calls':[{{'function':{{'name':'probe','arguments':{{'value':7}}}}}}]}},'done':True,'done_reason':'stop'}})
   else: self.send({{'message':{{'content':'{{"ok": true}}'}},'done':True,'done_reason':'stop'}})
  else:self.send({{}})
 def send(self,obj):
  raw=json.dumps(obj).encode()+b'\\n'; self.send_response(200);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
 def log_message(self,*args):pass
HTTPServer(('127.0.0.1',{port}),H).serve_forever()
'''
    asset=tmp_path/'fixture.tgz'
    with tarfile.open(asset,'w:gz') as tar:
        item=tarfile.TarInfo('ollama');b=code.encode();item.size=len(b);item.mode=0o755;tar.addfile(item,io.BytesIO(b))
    digest=hashlib.sha256(asset.read_bytes()).hexdigest()
    monkeypatch.setattr(m,'platform_asset',lambda:(asset.name,digest))
    monkeypatch.setattr(m,'_open',lambda *a,**kw:Response(asset.read_bytes(),{'Content-Length':str(asset.stat().st_size)}))
    monkeypatch.setenv('TEST_SECRET','do-not-inherit')
    manager=m.Manager(tmp_path)
    try:
        plan=manager.plan(TAG)
        with pytest.raises(Denied):manager.start(plan_id=plan['id'],approved=False)
        manager.start(plan_id=plan['id'],approved=True)
        state=_wait(manager);assert state['phase']=='Ready',state;assert state['tools_verified']
        assert state['running'];assert state['installed']
        config=json.loads((tmp_path/'models.json').read_text())[state['connection']]
        assert config['expected_digest']==D and config['tools'] and not config['external']
        manager.stop();assert not manager.status()['running']
        # Restart requires no registry or release download.
        def forbidden(*a,**k):raise AssertionError('network called during offline restart')
        monkeypatch.setattr(m,'manifest',forbidden);monkeypatch.setattr(m,'_open',forbidden)
        manager.start(restart=True);state=_wait(manager);assert state['phase']=='Ready',state
        manager.stop()
        path=manager.home/'runtimes'/digest/'payload'/'ollama';path.write_bytes(b'tampered')
        manager.start(restart=True);state=_wait(manager)
        assert state['phase']=='Failed' and 'integrity' in state['error'] and not state['running']
    finally:manager.close()


def test_plan_expiration_and_disk_change(tmp_path, monkeypatch):
    manager=m.Manager(tmp_path)
    monkeypatch.setattr(m,'_policy',lambda:None)
    monkeypatch.setattr(m,'platform_asset',lambda:('fixture.zip',D))
    monkeypatch.setattr(m,'manifest',lambda tag:(D,4))
    monkeypatch.setattr(m,'hardware',lambda root:{'ram_bytes':32*m.GIB,'workspace_free_bytes':100*m.GIB})
    plan=manager.plan(TAG);manager.plan_data['expires']=0
    with pytest.raises(Denied):manager.start(plan_id=plan['id'],approved=True)
    assert not manager.home.exists()
    plan=manager.plan(TAG)
    from collections import namedtuple
    monkeypatch.setattr(m.shutil,'disk_usage',lambda path:namedtuple('Disk','total used free')(100*m.GIB,100*m.GIB,0))
    manager.start(plan_id=plan['id'],approved=True)
    state=_wait(manager);assert state['phase']=='Failed' and 'disk' in state['error']
    manager.close()


def test_cancel_setup_before_install_publish(tmp_path, monkeypatch):
    manager=m.Manager(tmp_path)
    monkeypatch.setattr(m,'_policy',lambda:None)
    monkeypatch.setattr(m,'platform_asset',lambda:('fixture.zip',D))
    monkeypatch.setattr(m,'manifest',lambda tag:(D,4))
    monkeypatch.setattr(m,'hardware',lambda root:{'ram_bytes':32*m.GIB,'workspace_free_bytes':100*m.GIB})
    from collections import namedtuple
    monkeypatch.setattr(m.shutil,'disk_usage',lambda path:namedtuple('Disk','total used free')(100*m.GIB,0,100*m.GIB))
    entered=threading.Event()
    def download(asset,digest,target,event,progress):
        target.write_bytes(b'partial');entered.set();event.wait(5);m._cancel(event)
    monkeypatch.setattr(m,'_download',download)
    plan=manager.plan(TAG);manager.start(plan_id=plan['id'],approved=True)
    assert entered.wait(3);manager.stop();state=_wait(manager)
    assert state['phase']=='Cancelled' and not state['installed'] and not state['running']
    assert not list(manager.home.glob('install-*'))
    manager.close()


def test_http_managed_boundary(tmp_path):
    import http.client
    from agentic_pipeline.web_api import StudioServer
    server=StudioServer(tmp_path,0)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    def req(method,path,body=None,auth=True,origin=None):
        headers={'Authorization':'Bearer '+server.token} if auth else {}
        if method=='POST':headers.update({'Content-Type':'application/json','Origin':origin or server.origin})
        conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
        try:
            conn.request(method,'/api/v1/managed-ai/'+path,body=None if body is None else json.dumps(body),headers=headers)
            r=conn.getresponse();return r.status,json.loads(r.read())
        finally:conn.close()
    try:
        assert req('GET','status',auth=False)[0]==401
        assert req('POST','install',{'approved':True,'plan_id':'x'},origin='https://example.com')[0]==403
        assert req('POST','plan',{'tag':TAG})[0]==400
        assert req('GET','status')[1]['phase']=='Idle'
    finally:server.shutdown();server.server_close();thread.join()
