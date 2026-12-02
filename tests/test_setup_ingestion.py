"""Offline setup and lean API regression coverage."""
import asyncio
import json
import sqlite3
import threading
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import pytest
from agentic_pipeline.setup import initialise, health, configure_local, discover_local
from agentic_pipeline.contracts import PipelineError
from agentic_pipeline.storage import Store
from agentic_pipeline.web_api import StudioService


def test_first_run_preserves_existing_config(tmp_path):
    root=tmp_path/'new'
    report=initialise(root)
    assert report['initialised'] and set(report['created'])=={'input/','output/','pipelines/','storage.json','models.json'}
    original='{"memory":"json","cache":"ram","retrieval":"lexical"}'
    (root/'storage.json').write_text(original)
    assert initialise(root)['created']==[]
    assert (root/'storage.json').read_text()==original
    assert (root/'.pipeline/runs.sqlite').is_file()


def test_doctor_read_only_and_no_network(tmp_path):
    root=tmp_path/'absent'
    with patch('socket.create_connection',side_effect=AssertionError('network not permitted')):
        assert health(root)['ready']
    assert not root.exists()


def test_invalid_config_not_overwritten(tmp_path):
    p=tmp_path/'storage.json';p.write_text('{broken')
    assert not health(tmp_path)['ready']
    with pytest.raises(PipelineError): initialise(tmp_path)
    assert p.read_text()=='{broken'
    assert not (tmp_path/'.pipeline').exists()


def test_setup_rejects_unsafe_directory(tmp_path):
    other=tmp_path/'other';other.mkdir()
    (tmp_path/'input').symlink_to(other,target_is_directory=True)
    assert not health(tmp_path)['ready']
    with pytest.raises(PipelineError): initialise(tmp_path)


def test_missing_optional_driver_does_not_block_repair(tmp_path):
    initialise(tmp_path)
    (tmp_path/'storage.json').write_text('{"memory":"postgresql"}')
    with patch.dict('sys.modules',{'psycopg':None}):
        report=health(tmp_path)
        assert report['ready']
        assert any(c['name']=='postgresql driver' and c['status']=='optional' for c in report['checks'])
        service=StudioService(tmp_path)
        assert service.request('GET','/runs',{})==[]
        assert service.request('GET','/artifacts',{})==[]
        assert service.request('GET','/automations',{})==[]
        service.request('POST','/storage',{'memory':'sqlite','cache':'sqlite','retrieval':'lexical'})


def test_bounded_history_queries(tmp_path):
    store=Store(tmp_path)
    try:
        with store.db:
            store.db.executemany('INSERT INTO runs(id,pipeline,snapshot,status,started) VALUES(?,?,?,?,?)',[(str(i),'p','{}','completed',i) for i in range(250)])
            store.db.executemany("INSERT INTO nodes(run,id,status) VALUES(?,?,'completed')",[(str(i),'n') for i in range(250)])
        assert len(store.run_rows(200))==200 and store.run_rows(1)[0]['id']=='249'
        assert len(store.artifact_rows(200))==200 and store.artifact_rows(1)[0]['run']=='249'
        assert len(store.run_rows())==250 and len(store.artifact_rows())==250
    finally:store.close()


def test_workflow_save_requires_explicit_replace(tmp_path):
    s=StudioService(tmp_path)
    draft=s.request('POST','/plan',{'source':{'format':'inline','text':'test'},'objective':'Convert format','destination':'output/test.jsonl'})
    payload=json.loads(json.dumps({'name':'demo',**draft}))
    s.request('POST','/workflows',payload)
    with pytest.raises(PipelineError,match='confirm replacement'):s.request('POST','/workflows',payload)
    assert s.request('POST','/workflows',{**payload,'replace':True})['saved']


def test_folder_guided_plan(tmp_path):
    s=StudioService(tmp_path);(tmp_path/'input/test.txt').write_text('test')
    draft=s.request('POST','/plan',{'source':{'format':'directory','path':'input','include':['*.txt'],'recursive':False},'objective':'Convert format','destination':'output/test.jsonl'})
    assert draft['pipeline']['nodes'][0]['config']['include']==['*.txt']


def test_explicit_local_discovery_and_configuration(tmp_path):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.path=='/api/tags'
            data=json.dumps({'models':[{'name':'small:latest'}]}).encode();self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever);thread.start()
    try:
        with patch('agentic_pipeline.setup.LOCAL_ENDPOINTS',{'ollama':(f'http://127.0.0.1:{server.server_port}','ollama')}):
            assert asyncio.run(discover_local())[0]['models']==['small:latest']
            configure_local(tmp_path,'ollama','small:latest','local-primary')
            config=json.loads((tmp_path/'models.json').read_text())['local-primary']
            assert not config['external'] and not config['tools'] and config['model']=='small:latest'
            with pytest.raises(PipelineError):configure_local(tmp_path,'ollama','small:latest','local-primary')
            with pytest.raises(PipelineError):configure_local(tmp_path,'ollama','missing','new-model')
    finally:server.shutdown();server.server_close();thread.join()


def test_preview_verifies_once(tmp_path):
    s=StudioService(tmp_path)
    from agentic_pipeline.engine import Engine
    from agentic_pipeline.workflows import plan
    p=plan({'format':'inline','text':'test'},'Convert format','output/test.jsonl')
    e=Engine(tmp_path)
    try:asyncio.run(e.run(p))
    finally:e.close()
    a=s.request('GET','/artifacts',{})[0];digest=json.loads(a['artifact'])['digest']
    original=Store.verify;calls=[]
    def verify(self,*args,**kwargs):calls.append(1);return original(self,*args,**kwargs)
    with patch.object(Store,'verify',verify):
        assert 'test' in s.request('GET','/artifacts/'+digest,{})['preview']
    assert len(calls)==1

@pytest.mark.parametrize('data', ['[]',' [ 1, 2, 3 ] \n','[1.5, -2.3e+12, 4e-2, 0, 12345]','[{"a":[1,2,{"b":"[x], \\\""}]},null,true,false,"a,b"]','{"record": [1, 2]}','  "single"  ','["'+('x'*120)+'", 3]'])
def test_incremental_json_matches_strict_json(data):
    import io
    from agentic_pipeline.json_stream import records
    expected=json.loads(data);expected=expected if isinstance(expected,list) else [expected]
    for chunk_size in (1,2,3,7,32,65536):
        assert list(records(io.StringIO(data),max_chars=10000,chunk_size=chunk_size))==expected

@pytest.mark.parametrize('data',['[1,]','[1 2]','[1] extra','[','[NaN]','[{"x":1,"x":2}]','[1e999]','[01]','[1e+]','["unfinished]'])
def test_incremental_json_rejects_malformed(data):
    import io
    from agentic_pipeline.json_stream import records
    for chunk_size in (1,4,65536):
        with pytest.raises((PipelineError,ValueError)):list(records(io.StringIO(data),max_chars=10000,chunk_size=chunk_size))


def test_json_stream_is_incremental():
    import io
    from agentic_pipeline.json_stream import records
    stream=io.StringIO('[1,'+'2,'*200000+'3]')
    iterator=records(stream,max_chars=1000000,chunk_size=16)
    assert next(iterator)==1 and stream.tell()<100
    iterator.close()


def test_large_json_pipeline_streams(tmp_path):
    from agentic_pipeline.engine import Engine
    from agentic_pipeline.workflows import plan
    values=[{'text':'x'*140,'id':i} for i in range(8000)]
    source=tmp_path/'large.json';source.write_text(json.dumps(values))
    assert source.stat().st_size>1024**2
    e=Engine(tmp_path)
    try:
        result=asyncio.run(e.run(plan({'path':'large.json'},'Convert format','output/large.jsonl')))
        assert result['status']=='completed'
        with (tmp_path/'output/large.jsonl').open() as f:
            assert [json.loads(line) for line in f]==values
    finally:e.close()


def test_repeat_run_preserves_existing_output(tmp_path):
    import time
    service=StudioService(tmp_path)
    draft=service.request('POST','/plan',{'source':{'format':'inline','text':'new'},'objective':'Convert format','destination':'output/result.jsonl'})
    original=tmp_path/'output/result.jsonl';original.write_text('original\n')
    result=service.request('POST','/run',{'pipeline':draft['pipeline'],'fresh_outputs':True})
    deadline=time.monotonic()+5
    while service.status()['busy'] and time.monotonic()<deadline:time.sleep(.01)
    assert not service.status()['busy'] and not service.status()['error']
    assert original.read_text()=='original\n'
    target=tmp_path/result['renamed']['output/result.jsonl']
    assert json.loads(target.read_text())=={'text':'new'}
    assert draft['pipeline']['nodes'][-1]['config']['path']=='output/result.jsonl'
