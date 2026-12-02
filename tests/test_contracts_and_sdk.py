import asyncio,json,os,sqlite3,subprocess,sys,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from agentic_pipeline import Engine,Pipeline,Processor,PipelineError
from agentic_pipeline.contracts import Denied,ConfigError
from agentic_pipeline.local_model import evaluate,SCHEMA
from agentic_pipeline.providers import Model,OpenAICompatible,make_provider
from agentic_pipeline.agents import Tool
from agentic_pipeline.security import safe_path
from agentic_pipeline.editing import save_definition
from agentic_pipeline.templates import pipeline_template

class ContractsAndSDK(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.e=Engine(self.root)
        (self.root/'data.txt').write_text('invoice payment\nserver error\noffice hours\n')
    async def asyncTearDown(self): self.e.close(); self.tmp.cleanup()
    def p(self,*nodes,**options): return Pipeline.parse({'id':'upgrade','nodes':[{'id':'load','kind':'input','config':{'path':'data.txt'}},*nodes],**options})
    def n(self,id,kind,deps=('load',),**config): return {'id':id,'kind':kind,'depends_on':list(deps),'config':config}
    def rows(self,r,nid):
        from agentic_pipeline.storage import Artifact
        return list(self.e.store.records(Artifact(**json.loads(next(n['artifact'] for n in r['nodes'] if n['id']==nid)))))
    async def test_offline_model_pipeline(self):
        r=await self.e.run(self.p(self.n('classify','agent',model='tiny-classifier',objective='Classify',schema=SCHEMA)))
        self.assertEqual(r['status'],'completed'); self.assertEqual([x['label'] for x in self.rows(r,'classify')],['billing','technical','general']); self.assertEqual(evaluate()['correct'],6)
    async def test_cache_hit(self):
        p=self.p(self.n('clean','normalise'),cache=True)
        r1=await self.e.run(p); r2=await self.e.run(p)
        self.assertEqual(r2['status'],'completed'); self.assertEqual(r2['nodes'][1]['attempts'],0)
        self.assertEqual(self.rows(r1,'clean'),self.rows(r2,'clean'))
        self.assertTrue(self.e.store.db.execute("SELECT 1 FROM events WHERE run=? AND event='node.cache_hit'",(r2['id'],)).fetchone())
    async def test_changed_input_refuses_resume(self):
        r=await self.e.run(self.p(self.n('approval','approval'))); (self.root/'data.txt').write_text('changed')
        with self.assertRaises(PipelineError): await self.e.resume(r['id'],approved=True)
    async def test_concurrent_run_lock(self):
        r=await self.e.run(self.p(self.n('approval','approval')))
        with self.e.store.ownership(r['id']):
            other=Engine(self.root)
            try:
                with self.assertRaises(PipelineError): await other.resume(r['id'],approved=True)
            finally: other.close()
    async def test_crash_recovery(self):
        # A real child acquires the OS lock, marks a deterministic stage running,
        # then exits abruptly without closing SQLite or releasing the lock explicitly.
        p=self.p(self.n('approval','approval'),self.n('clean','normalise',('approval',)))
        r=await self.e.run(p); rid=r['id']
        script='''from agentic_pipeline import Engine
import os,sys
from pathlib import Path
e=Engine(Path(sys.argv[1])); rid=sys.argv[2]
with e.store.ownership(rid):
 e.store.claim(rid); e.store.node(rid,'approval','running'); os._exit(91)
'''
        env={**os.environ,'PYTHONPATH':str(Path(__file__).resolve().parents[1]/'src')}
        child=await asyncio.to_thread(subprocess.run,[sys.executable,'-c',script,str(self.root),rid],env=env,timeout=10)
        self.assertEqual(child.returncode,91)
        resumed=await self.e.resume(rid,approved=True)
        self.assertEqual(resumed['status'],'completed'); self.assertEqual(resumed['nodes'][0]['attempts'],1)
        self.assertTrue(self.e.store.db.execute("SELECT 1 FROM events WHERE run=? AND event='run.interrupted'",(rid,)).fetchone())
    async def test_branch_continue(self):
        r=await self.e.run(self.p(self.n('bad','validate',schema={'type':'integer'}),self.n('good','normalise'),self.n('blocked','identity',('bad',)),on_error='continue'))
        self.assertEqual(r['status'],'completed_with_errors'); self.assertEqual({x['id']:x['status'] for x in r['nodes']},{'load':'completed','bad':'failed','good':'completed','blocked':'blocked'})
    async def test_directory_ingestion(self):
        d=self.root/'docs'; d.mkdir(); (d/'a.txt').write_text('Hello'); (d/'b.html').write_text('<p>World</p><script>danger</script>')
        p=Pipeline.parse({'id':'docs','nodes':[{'id':'load','kind':'input','config':{'path':'docs','include':['*.txt','*.html']}}]})
        r=await self.e.run(p); self.assertEqual(r['status'],'completed'); self.assertEqual(self.rows(r,'load'),[{'source':'docs/a.txt','record':{'text':'Hello'}},{'source':'docs/b.html','record':{'text':'World'}}])
    async def test_sqlite_import(self):
        db=sqlite3.connect(self.root/'data.sqlite'); db.execute('CREATE TABLE test(value INTEGER)'); db.execute('INSERT INTO test VALUES (3)'); db.commit(); db.close()
        p=Pipeline.parse({'id':'sql','nodes':[{'id':'load','kind':'input','config':{'path':'data.sqlite','table':'test'}}]})
        r=await self.e.run(p); self.assertEqual(self.rows(r,'load'),[{'value':3}])
    async def test_profile_cast(self):
        (self.root/'data.txt').write_text(''); (self.root/'data.csv').write_text('n,name\n2,\n4,a\n')
        p=Pipeline.parse({'id':'profile','nodes':[{'id':'load','kind':'input','config':{'path':'data.csv'}},self.n('cast','cast',types={'n':'integer'}),self.n('fill','fill_missing',('cast',),defaults={'name':'unknown'}),self.n('profile','profile',('fill',))]})
        r=await self.e.run(p); self.assertEqual(r['status'],'completed'); self.assertEqual(self.rows(r,'profile')[0]['fields']['n']['numeric']['mean'],3)
    async def test_chunk_retrieve(self):
        r=await self.e.run(self.p(self.n('chunk','chunk',size=100),self.n('query','retrieve',('chunk',),query='server',limit=1)))
        self.assertEqual(self.rows(r,'query')[0]['record']['text'],'server error')
    async def test_memory_scope(self):
        self.e.store.memory_set('agent-a','topic',{'value':'private'}); self.e.store.memory_set('agent-b','topic','other')
        self.assertEqual(self.e.store.memory_list('agent-a','private')[0]['value'],{'value':'private'}); self.assertEqual(self.e.store.memory_list('agent-b','private'),[])
        self.assertEqual(self.e.store.memory_delete('agent-a','topic'),1)
    async def test_custom_tool_validation(self):
        class Mock:
            calls=0
            async def chat(self,*args,**kw):
                self.calls+=1
                return {'message':{'tool_calls':[{'id':'x','function':{'name':'length','arguments':'{}'}}]}} if self.calls%2 else {'message':{'content':'{"ok":true}'}}
        self.e.providers['fixture']=Mock()
        self.e.register_tool('length',Tool('Length',{'type':'object','additionalProperties':False},lambda row,args:len(row['text']),{'type':'integer'}))
        r=await self.e.run(self.p(self.n('agent','agent',model='fixture',objective='Test',schema={'type':'object'},tools=['length'])))
        self.assertEqual(r['status'],'completed'); self.assertEqual(r['tool_calls'],3)
    async def test_per_provider_concurrency(self):
        class Mock:
            active=peak=0
            async def chat(self,*args,**kw):
                self.active+=1; self.peak=max(self.peak,self.active); await asyncio.sleep(.01); self.active-=1
                return {'message':{'content':'{}'}}
        m=Mock(); self.e.providers['fixture']=m; cfg={'model':'fixture','objective':'Test','schema':{'type':'object'}}
        r=await self.e.run(self.p(self.n('a','agent',**cfg),self.n('b','agent',**cfg),limits={'provider_concurrency':1}))
        self.assertEqual(r['status'],'completed'); self.assertEqual(m.peak,1)
    async def test_builder(self):
        p=pipeline_template('clean','data.txt','output/x.jsonl'); raw=json.dumps(p.snapshot())
        order=save_definition(self.root,'pipelines/clean.json',raw,self.e); self.assertEqual(order[0],'input')
        with self.assertRaises(FileExistsError): save_definition(self.root,'pipelines/clean.json',raw,self.e)
    async def test_hardlink_and_windows_path(self):
        for name in ['CON.txt','data.txt:secret','folder\\data.txt']:
            with self.assertRaises(Denied): safe_path(self.root,name)
        try: os.link(self.root/'data.txt',self.root/'hard.txt')
        except OSError: self.skipTest('Hard link unavailable')
        with self.assertRaises(Denied): safe_path(self.root,'hard.txt')
    async def test_dns_private_address(self):
        provider=OpenAICompatible(Model('https://example.com/v1','test',external=True))
        with patch('socket.getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',443))]):
            with self.assertRaises(Denied): await provider.discover()
    async def test_agent_scoped_memory_context(self):
        class Mock:
            async def chat(self,messages,**kw):
                payload=json.loads(messages[1]['content']); assert payload['untrusted_memory']==[{'key':'topic','value':'allowed'}]
                return {'message':{'content':'{}'}}
        self.e.providers['fixture']=Mock(); self.e.store.memory_set('one','topic','allowed'); self.e.store.memory_set('two','topic','denied')
        r=await self.e.run(self.p(self.n('agent','agent',model='fixture',objective='Check',schema={'type':'object'},memory_scope='one')))
        self.assertEqual(r['status'],'completed')
    async def test_external_memory_denied(self):
        self.e.models['cloud']=Model('https://example.com/v1','x',external=True)
        with self.assertRaises(Denied): self.e.validate(self.p(self.n('agent','agent',model='cloud',objective='Check',schema={'type':'object'},memory_scope='one'),local_only=False))
    async def test_provider_retry(self):
        from agentic_pipeline.contracts import TransientError
        class Mock:
            calls=0
            async def chat(self,*args,**kwargs):
                self.calls+=1
                if self.calls==1: raise TransientError('Fixture temporary failure')
                return {'message':{'content':'{}'}}
        self.e.providers['fixture']=Mock(); r=await self.e.run(self.p(self.n('agent','agent',model='fixture',objective='Check',schema={'type':'object'},request_retries=1)))
        self.assertEqual(r['status'],'completed'); self.assertEqual(r['model_calls'],4)
    async def test_audit_offline(self):
        from agentic_pipeline.audit import audit
        result=audit(); self.assertEqual(result['live_vulnerability_database'],'not queried'); self.assertEqual(result['interpreter_and_os'],'not audited')
    async def test_model_config_write(self):
        from agentic_pipeline.editing import save_model
        raw={'base_url':'http://127.0.0.1:11434','model':'smollm2:135m','protocol':'ollama'}
        save_model(self.root,'local',raw); self.assertEqual(json.loads((self.root/'models.json').read_text())['local']['protocol'],'ollama')
        with self.assertRaises(PipelineError): save_model(self.root,'local',raw)
    async def test_invalid_run_id(self):
        with self.assertRaises(PipelineError): await self.e.resume('../outside')
    async def test_native_ollama_contract(self):
        requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def respond(self,data): self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(data).encode())
            def do_GET(self): requests.append(self.path); self.respond({'models':[{'name':'fixture'}]})
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length']))); requests.append((self.path,data)); self.respond({'message':{'role':'assistant','content':'{}'},'done':True,'done_reason':'stop','eval_count':2})
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler); t=threading.Thread(target=server.serve_forever,daemon=True); t.start()
        try:
            provider=make_provider(Model.parse({'base_url':f'http://127.0.0.1:{server.server_port}','model':'fixture','protocol':'ollama','structured':True})); self.assertEqual(await provider.discover(),['fixture']); result=await provider.chat([],tools=[],schema={'type':'object'},max_tokens=10)
            self.assertEqual(result['usage']['completion_tokens'],2); self.assertEqual(requests[0],'/api/tags'); self.assertEqual(requests[1][0],'/api/chat'); self.assertEqual(requests[1][1]['format'],{'type':'object'})
        finally: await asyncio.to_thread(server.shutdown); server.server_close(); t.join()

if __name__=='__main__': unittest.main()
