import asyncio
from contextlib import contextmanager
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from dataclasses import asdict
from unittest.mock import patch
import pytest
from agentic_pipeline.providers import Model,make_provider,checked_vectors
from agentic_pipeline.local_ai import local_config,probe_runtime,model_catalogue,LMStudioManagement,pull_ollama,capability_probe
from agentic_pipeline.contracts import PipelineError,Denied,Pipeline
from agentic_pipeline.engine import Engine
from agentic_pipeline.web_api import StudioService
from agentic_pipeline.pipelinebench import cases,benchmark

@contextmanager
def fixture_server(respond):
    requests=[]
    class Handler(BaseHTTPRequestHandler):
        def handle_fixture(self):
            data=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))) or b'null')
            requests.append((self.path,data)); result=respond(self.path,data)
            raw=json.dumps(result).encode(); self.send_response(200); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
        do_GET=do_POST=handle_fixture
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler); thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:yield f'http://127.0.0.1:{server.server_port}',requests
    finally:server.shutdown();server.server_close();thread.join()

DIGEST='a'*64

def test_catalogue(tmp_path):
    result=model_catalogue(tmp_path);assert len(result['runtimes'])>=9;assert len(result['models'])>=6;assert result['hardware']['gpu_vram_bytes'] is None
    assert all(x['url'].startswith('http://127.0.0.1:') for x in result['runtimes'])

@pytest.mark.parametrize('runtime',['llama.cpp','lm-studio','mlx-lm','vllm','sglang','localai','unsloth','koboldcpp','jan','textgen','docker-model-runner','custom'])
def test_compatible_presets(runtime):
    config=local_config(runtime,'fixture'); assert not config.external and config.protocol=='openai';assert config.endpoint().endswith('/v1')

@pytest.mark.parametrize('opts',[{'url':'http://169.254.169.254'},{'url':'http://localhost:1234'},{'temperature':True},{'top_p':1.1},{'context_tokens':-1},{'expected_digest':'abc'},{'keep_alive_seconds':3601}])
def test_unsafe_model_config(opts):
    with pytest.raises(PipelineError):local_config('ollama','fixture',**opts)

def test_cloud_denied():
    with pytest.raises(Denied):local_config('ollama','model:cloud')

def test_ollama_multistep_native_tool_pipeline(tmp_path):
    def respond(path,body):
        if path=='/api/tags':return {'models':[{'name':'fixture:latest','size':123,'digest':DIGEST}]}
        assert path=='/api/chat';assert body['options']['num_ctx']==8192;assert body['think'] is False;assert body['keep_alive']==0
        if any(m['role']=='tool' for m in body['messages']):
            assert body['messages'][-1]['tool_name']=='record_lookup';assert json.loads(body['messages'][-1]['content'])['value']=='yes'
            assert isinstance(body['messages'][-2]['tool_calls'][0]['function']['arguments'],dict)
            return {'message':{'content':'{"result":"yes"}'},'done':True,'done_reason':'stop'}
        return {'message':{'content':'','tool_calls':[{'function':{'name':'record_lookup','arguments':{'field':'value'}}}]},'done':True}
    with fixture_server(respond) as (url,requests):
        model=local_config('ollama','fixture:latest',url=url,tools=True,structured=True,require_local_model=True,expected_digest=DIGEST,context_tokens=8192,thinking=False,keep_alive_seconds=0)
        e=Engine(tmp_path,{'local':asdict(model)})
        try:
            p=Pipeline.parse({'id':'native-tools','nodes':[{'id':'input','kind':'input','config':{'format':'inline','records':[{'value':'yes'}]}},{'id':'agent','kind':'agent','depends_on':['input'],'config':{'model':'local','objective':'Look up value','tools':['record_lookup'],'schema':{'type':'object','properties':{'result':{'type':'string'}},'required':['result']}}}]})
            result=asyncio.run(e.run(p));assert result['status']=='completed';assert result['model_calls']==2;assert len([r for r in requests if r[0]=='/api/chat'])==2
        finally:e.close()

@pytest.mark.parametrize('rows',[[],[{'name':'fixture','size':1,'digest':'b'*64}],[{'name':'fixture','size':1,'digest':DIGEST,'remote_host':'https://example.com'}],[{'name':'fixture','size':0,'digest':DIGEST}]])
def test_strict_ollama_inventory_denies_before_prompt(rows):
    with fixture_server(lambda p,b:{'models':rows}) as (url,requests):
        model=local_config('ollama','fixture',url=url,expected_digest=DIGEST,require_local_model=True)
        with pytest.raises(Denied):asyncio.run(make_provider(model).chat([],tools=[],schema=None,max_tokens=10))
        assert [r[0] for r in requests]==['/api/tags']

@pytest.mark.parametrize('vectors',[[[0,0]],[[True,1]],[[float('inf')]],[[1],[1,2]],[]])
def test_bad_vectors(vectors):
    with pytest.raises(PipelineError):checked_vectors(vectors,1)

def test_embedding_and_hybrid_workflow(tmp_path):
    def respond(path,body):
        if path=='/api/embed':return {'embeddings':[[1,0] if 'apple' in t else [0,1] for t in body['input']]}
        raise AssertionError(path)
    with fixture_server(respond) as (url,requests):
        model=local_config('ollama','embed',url=url,embeddings=True)
        e=Engine(tmp_path,{'embed':asdict(model)})
        try:
            p=Pipeline.parse({'id':'hybrid','cache':True,'nodes':[{'id':'input','kind':'input','config':{'format':'inline','records':[{'text':'banana'},{'text':'apple'}]}},{'id':'search','kind':'hybrid_retrieve','depends_on':['input'],'config':{'model':'embed','query':'apple','limit':1}}]})
            result=asyncio.run(e.run(p));assert result['status']=='completed';assert result['model_calls']==2
            node=next(n for n in e.inspect(result['id'])['nodes'] if n['id']=='search'); digest=json.loads(node['artifact'])['digest'];assert e.read_artifact(digest)[0]['record']['text']=='apple'
        finally:e.close()

def test_compatible_probe_embeddings():
    def respond(path,body):
        if path=='/v1/models':return {'data':[{'id':'local'},{'id':'remote:cloud'}]}
        if path=='/v1/embeddings':return {'data':[{'index':1,'embedding':[0,1]},{'index':0,'embedding':[1,0]}]}
        return {'choices':[{'message':{'content':'{"ok":true}'},'finish_reason':'stop'}]}
    with fixture_server(respond) as (url,requests):
        assert asyncio.run(probe_runtime('llama.cpp',url+'/v1'))['models']==['local']
        m=local_config('llama.cpp','local',url=url+'/v1',embeddings=True,structured=True)
        assert asyncio.run(make_provider(m).embed(['one','two']))==[[1,0],[0,1]]
        assert asyncio.run(capability_probe(m))['passed']

def test_lm_native_inventory_and_load():
    def respond(path,body):
        if path=='/api/v1/models':return {'models':[{'key':'local','type':'llm','loaded_instances':[]}]}
        if path=='/api/v1/models/load':assert body['model']=='local';return {'status':'loaded','instance_id':'local:1'}
        if path=='/api/v1/models/unload':return {'instance_id':body['instance_id']}
        raise AssertionError(path)
    with fixture_server(respond) as (url,requests):
        lm=LMStudioManagement(url+'/v1'); assert asyncio.run(lm.inventory())[0]['key']=='local';assert asyncio.run(lm.load('local'))['instance_id']=='local:1';assert asyncio.run(lm.unload('local:1'))['response_received']
        with pytest.raises(Denied):asyncio.run(lm.load('not-installed'))

def test_download_requires_explicit_approval_and_pin():
    with pytest.raises(Denied):asyncio.run(pull_ollama('granite4.2:3b',expected_digest=DIGEST))
    with pytest.raises(Denied):asyncio.run(pull_ollama('untrusted/model',expected_digest=DIGEST,approved=True))
    with pytest.raises(PipelineError):asyncio.run(pull_ollama('granite4.2:3b',expected_digest='',approved=True))
    def respond(path,body):
        if path=='/api/pull':return {'status':'success'}
        return {'models':[{'name':'granite4.2:3b','size':12,'digest':DIGEST}]}
    with fixture_server(respond) as (url,requests):
        from agentic_pipeline.local_ai import RUNTIMES
        with patch.dict(RUNTIMES,{'ollama':(url,'ollama','','')}):
            result=asyncio.run(pull_ollama('granite4.2:3b',expected_digest=DIGEST,approved=True));assert result['verified_against_expected'] and not result['activated']
            with pytest.raises(Denied):asyncio.run(pull_ollama('granite4.2:3b',expected_digest='b'*64,approved=True))

def test_onboarding_api_requires_confirmation(tmp_path):
    service=StudioService(tmp_path); assert service.request('GET','/local-ai',{})['runtimes']
    raw={'name':'local','runtime':'llama.cpp','model':'test','options':{}}
    with pytest.raises(PipelineError):service.request('POST','/local-ai/connect',raw)
    assert service.request('POST','/local-ai/connect',{**raw,'offline_ack':True})['saved']
    with pytest.raises(PipelineError):service.request('POST','/local-ai/connect',{**raw,'offline_ack':True})

def test_benchmark_cases_and_report():
    fixtures=list(cases()); assert len(fixtures)==len({c.id for c in fixtures})==320
    with fixture_server(lambda p,b:{'choices':[{'message':{'content':json.dumps(fixtures[0].expected)},'finish_reason':'stop'}]}) as (url,requests):
        model=local_config('llama.cpp','fixture',url=url+'/v1',structured=True);result=asyncio.run(benchmark(model,1));assert result['passed']==result['executed']==1


def test_llama_native_health():
    from agentic_pipeline.local_ai import llama_health
    with fixture_server(lambda path,body:{'status':'ok'}) as (url,requests):
        assert asyncio.run(llama_health(url+'/v1'))['ready'];assert requests==[('/v1/health',None)]
