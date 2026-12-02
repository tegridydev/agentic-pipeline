import asyncio,json,sys,tempfile,unittest,threading,os
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from agentic_pipeline import Engine,Pipeline,Processor
from agentic_pipeline.contracts import ConfigError,Denied,PipelineError
from agentic_pipeline.providers import Model,OpenAICompatible
from agentic_pipeline.security import safe_path
from agentic_pipeline.schemas import check_schema,validate

class EngineTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.e=Engine(self.root)
        (self.root/'data.csv').write_text('name,city\n Alice ,Brisbane\nAlice,Brisbane\nBob,Sydney\n')
    async def asyncTearDown(self): self.e.close(); self.tmp.cleanup()
    def p(self,*nodes,**kw): return Pipeline.parse({'id':'test','nodes':[{'id':'load','kind':'input','config':{'path':'data.csv'}},*nodes],**kw})
    def n(self,id,kind,deps=('load',),**cfg): return {'id':id,'kind':kind,'depends_on':list(deps),'config':cfg}
    async def test_clean_export(self):
        p=self.p(self.n('clean','normalise'),self.n('unique','deduplicate',('clean',)),self.n('write','output',('unique',),path='output/x.jsonl'))
        r=await self.e.run(p); self.assertEqual(r['status'],'completed'); self.assertEqual(len((self.root/'output/x.jsonl').read_text().splitlines()),2); self.assertEqual(len(self.e.artifacts()),4)
    async def test_cycle(self):
        with self.assertRaises(ConfigError): self.e.validate(self.p(self.n('a','identity',('b',)),self.n('b','identity',('a',))))
    async def test_duplicate(self):
        with self.assertRaises(ConfigError): self.e.validate(self.p(self.n('load','identity')))
    async def test_missing_dependency(self):
        with self.assertRaises(ConfigError): self.e.validate(self.p(self.n('a','identity',('missing',))))
    async def test_parallel_branch_merge(self):
        p=self.p(self.n('a','filter',field='city',equals='Brisbane'),self.n('b','filter',field='city',equals='Sydney'),self.n('merge','merge',('a','b')),self.n('write','output',('merge',),path='output/x.json'))
        r=await self.e.run(p); self.assertEqual(r['status'],'completed'); self.assertEqual(len(json.loads((self.root/'output/x.json').read_text())),3)
    async def test_branch_skip(self):
        n=self.n('a','identity'); n['when']={'node':'load','min_records':4}; r=await self.e.run(self.p(n,self.n('b','identity',('a',))))
        self.assertEqual({x['id']:x['status'] for x in r['nodes']}['b'],'skipped')
    async def test_approval_resume(self):
        p=self.p(self.n('approve','approval'),self.n('write','output',('approve',),path='output/a.jsonl')); r=await self.e.run(p)
        self.assertEqual(r['status'],'awaiting_approval'); self.assertFalse((self.root/'output/a.jsonl').exists()); r=await self.e.resume(r['id'],approved=True); self.assertEqual(r['status'],'completed'); self.assertEqual(r['nodes'][0]['attempts'],1)
    async def test_corruption(self):
        r=await self.e.run(self.p(self.n('approve','approval'))); artifact=json.loads(r['nodes'][0]['artifact']); self.e.store.path(artifact['digest']).write_text('bad')
        with self.assertRaises(PipelineError): await self.e.resume(r['id'],approved=True)
    async def test_limit(self):
        r=await self.e.run(self.p(limits={'max_records':2})); self.assertEqual(r['status'],'failed'); self.assertEqual(r['nodes'][0]['error'],'BudgetError')
    async def test_path_traversal(self):
        with self.assertRaises(Denied): self.e.validate(self.p(self.n('write','output',path='output/../evil.json')))
    async def test_sensitive_path(self):
        with self.assertRaises(Denied): safe_path(self.root,'.env.production')
    async def test_symlink(self):
        try: (self.root/'link').symlink_to(self.root/'data.csv')
        except OSError: self.skipTest('Symlink unavailable')
        with self.assertRaises(Denied): safe_path(self.root,'link')
    async def test_overwrite(self):
        (self.root/'output').mkdir(); (self.root/'output/x.json').write_text('original'); r=await self.e.run(self.p(self.n('write','output',path='output/x.json')))
        self.assertEqual(r['status'],'failed'); self.assertEqual((self.root/'output/x.json').read_text(),'original')
    async def test_csv_formula(self):
        (self.root/'data.csv').write_text('name,city\n=1+1,x\n'); r=await self.e.run(self.p(self.n('write','output',path='output/x.csv')))
        self.assertEqual(r['status'],'completed'); self.assertIn("'=1+1",(self.root/'output/x.csv').read_text())
    async def test_html_escape(self):
        (self.root/'data.csv').write_text('name,city\n<script>,x\n'); r=await self.e.run(self.p(self.n('write','output',path='output/x.html')))
        self.assertEqual(r['status'],'completed'); self.assertIn('&lt;script&gt;',(self.root/'output/x.html').read_text())
    async def test_custom(self):
        async def custom(ctx,rows,cfg):
            async for row in rows: yield {'length':len(row['name'])}
        self.e.register_processor('length',Processor(custom)); r=await self.e.run(self.p(self.n('custom','length'))); self.assertEqual(r['status'],'completed')
    async def test_cancel(self):
        started=asyncio.Event()
        async def slow(ctx,rows,cfg):
            started.set(); await asyncio.sleep(60); yield {}
        self.e.register_processor('slow',Processor(slow)); task=asyncio.create_task(self.e.run(self.p(self.n('slow','slow')))); await started.wait(); task.cancel()
        with self.assertRaises(asyncio.CancelledError): await task
        self.assertEqual(self.e.runs()[0]['status'],'cancelled')
    async def test_timeout(self):
        async def slow(ctx,rows,cfg): await asyncio.sleep(5); yield {}
        self.e.register_processor('slow',Processor(slow)); n=self.n('slow','slow'); n['timeout']=1; r=await self.e.run(self.p(n)); self.assertEqual(r['status'],'failed')
    async def test_agent_budget(self):
        class Mock:
            async def chat(self,*a,**kw): return {'message':{'content':'{"ok":true}'}}
        self.e.providers['mock']=Mock(); n=self.n('agent','agent',model='mock',objective='Extract',schema={'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok']}); r=await self.e.run(self.p(n,limits={'model_requests':1})); self.assertEqual(r['status'],'failed'); self.assertEqual(r['model_calls'],1)
    async def test_agent_denial(self):
        class Mock:
            async def chat(self,*a,**kw): return {'message':{'tool_calls':[{'id':'1','function':{'name':'shell','arguments':'{}'}}]}}
        self.e.providers['mock']=Mock(); r=await self.e.run(self.p(self.n('agent','agent',model='mock',objective='Extract',schema={'type':'object'})))
        self.assertEqual(r['status'],'failed'); self.assertEqual(r['nodes'][1]['error'],'Denied'); self.assertEqual(r['tool_calls'],0)
    async def test_agent_tools_and_repair(self):
        class Mock:
            def __init__(self): self.calls=0
            async def chat(self,messages,**kw):
                self.calls+=1; step=self.calls%3
                if step==1: return {'message':{'tool_calls':[{'id':'1','function':{'name':'record_keys','arguments':'{}'}}]}}
                if step==2: return {'message':{'content':'not json'}}
                return {'message':{'content':'{"ok":true}'}}
        self.e.providers['mock']=Mock(); r=await self.e.run(self.p(self.n('agent','agent',model='mock',objective='Extract',schema={'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok']},tools=['record_keys'])))
        self.assertEqual(r['status'],'completed'); self.assertEqual(r['tool_calls'],3); self.assertEqual(r['model_calls'],9)
    async def test_local_policy(self):
        self.e.models['cloud']=Model('https://example.com/v1','x',external=True)
        with self.assertRaises(Denied): self.e.validate(self.p(self.n('agent','agent',model='cloud',objective='Extract',schema={'type':'object'})))
    async def test_schema_reject_unknown(self):
        with self.assertRaises(ConfigError): check_schema({'type':'string','pattern':'a'})
        with self.assertRaises(PipelineError): validate(True,{'type':'integer'})
    async def test_bad_csv(self):
        (self.root/'data.csv').write_text('a,b\n1\n'); r=await self.e.run(self.p()); self.assertEqual(r['status'],'failed')
    async def test_output_no_replay(self):
        (self.root/'output').mkdir(); (self.root/'output/x.json').write_text('existing'); r=await self.e.run(self.p(self.n('write','output',path='output/x.json')))
        with self.assertRaises(PipelineError): await self.e.resume(r['id'])

class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_contract(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_GET(self): self.respond({'data':[{'id':'test-model'}]})
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length']))); self.respond({'choices':[{'message':{'content':json.dumps({'model':data['model']})},'finish_reason':'stop'}]})
            def respond(self,data):
                self.send_response(200); self.send_header('Content-Type','application/json'); self.end_headers(); self.wfile.write(json.dumps(data).encode())
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler); thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        try:
            provider=OpenAICompatible(Model(f'http://127.0.0.1:{server.server_port}/v1','test-model')); self.assertEqual(await provider.discover(),['test-model']); r=await provider.chat([],tools=[],schema=None,max_tokens=10); self.assertEqual(json.loads(r['message']['content'])['model'],'test-model')
        finally: await asyncio.to_thread(server.shutdown); server.server_close(); thread.join()
    async def test_deny_nonlocal(self):
        with self.assertRaises(Denied): Model('http://169.254.169.254','x').endpoint()

if __name__=='__main__': unittest.main()
