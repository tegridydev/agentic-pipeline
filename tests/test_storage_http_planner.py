"""Native storage and actual loopback HTTP regression tests."""
import json, tempfile, threading, time, unittest, http.client
from pathlib import Path
from unittest.mock import patch
from agentic_pipeline.storage import Store
from agentic_pipeline.web_api import StudioServer
from agentic_pipeline.contracts import PipelineError
from agentic_pipeline.backends import DEFAULT
from agentic_pipeline.database_adapters import postgres_options

class StorageTests(unittest.TestCase):
    def setUp(self): self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)
    def tearDown(self): self.temp.cleanup()
    def config(self,**changes): (self.root/'storage.json').write_text(json.dumps({**DEFAULT,**changes}))
    def test_json_memory_persistence_and_scope(self):
        self.config(memory='json'); s=Store(self.root); s.memory_set('project','fact',{'text':'blue ocean'}); s.close()
        s=Store(self.root)
        try:
            self.assertEqual(s.memory_search('project','ocean')[0]['key'],'fact'); self.assertEqual(s.memory_list('other'),[]); self.assertEqual(s.memory_delete('project','fact'),1)
        finally:s.close()
    def test_ram_memory_shared_and_isolated(self):
        self.config(memory='ram'); a=Store(self.root); b=Store(self.root)
        try:
            a.memory_set('project','a',{'v':1}); v=b.memory_list('project'); v[0]['value']['v']=2; self.assertEqual(a.memory_list('project')[0]['value']['v'],1); self.assertFalse(b.memory_list('other'))
        finally:a.close();b.close()
    def test_disabled_memory(self):
        self.config(memory='disabled'); s=Store(self.root)
        try:
            self.assertEqual(s.memory_list('project'),[])
            with self.assertRaises(PipelineError):s.memory_set('project','a',1)
        finally:s.close()
    def test_fts5_existing_records_updates_deletes(self):
        s=Store(self.root);s.memory_set('project','one','blue ocean');s.close();self.config(retrieval='fts5');s=Store(self.root)
        try:
            self.assertEqual(s.memory_search('project','ocean')[0]['key'],'one');s.memory_set('project','one','red sky');self.assertFalse(s.memory_search('project','ocean'));self.assertTrue(s.memory_search('project','sky'));s.memory_set('other','one','red sky');s.memory_delete('project','one');self.assertFalse(s.memory_search('project','sky'));self.assertTrue(s.memory_search('other','sky'))
        finally:s.close()
    def test_ram_cache_verified(self):
        import asyncio
        from agentic_pipeline import Limits
        self.config(cache='ram'); s=Store(self.root)
        async def rows():yield {'x':1}
        a=asyncio.run(s.put(rows(),Limits()));s.cache_put('key',a);b=Store(self.root)
        try:
            self.assertEqual(b.cache_get('key'),a);b.path(a.digest).write_text('bad');self.assertIsNone(b.cache_get('key'))
        finally:s.close();b.close()
    def test_backend_settings_validation(self):
        self.config(memory='ram',retrieval='fts5')
        with self.assertRaises(PipelineError):Store(self.root)
    def test_missing_driver(self):
        self.config(memory='postgresql')
        with patch.dict('sys.modules',{'psycopg':None}):
            with self.assertRaisesRegex(PipelineError,'psycopg'):Store(self.root)
        self.config(cache='redis')
        with patch.dict('sys.modules',{'redis':None}):
            with self.assertRaisesRegex(PipelineError,'redis'):Store(self.root)
    def test_postgres_fixed_loopback(self):
        with patch.dict('os.environ',{'PIPELINE_PG_HOST':'example.com','PIPELINE_PG_PORT':'5433'}):
            self.assertEqual(postgres_options()['host'],'127.0.0.1');self.assertEqual(postgres_options()['port'],5433)

class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.server=StudioServer(self.root);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
    def tearDown(self):self.server.shutdown();self.server.server_close();self.thread.join();self.temp.cleanup()
    def req(self,method,path,data=None,headers=None,auth=True):
        h={'Origin':self.server.origin};
        if auth:h['Authorization']='Bearer '+self.server.token
        if data is not None:h['Content-Type']='application/json'
        h.update(headers or {});c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        try:
            c.request(method,path,body=json.dumps(data) if data is not None else None,headers=h);r=c.getresponse();body=r.read();return r.status,json.loads(body) if 'json' in r.getheader('Content-Type','') else body
        finally:c.close()
    def api(self,method,path,data=None):
        code,value=self.req(method,'/api/v1'+path,data);self.assertEqual(code,200,value);return value
    def plan(self):return self.api('POST','/plan',{'source':{'format':'inline','records':[{'name':' A '},{'name':'A'}]},'objective':'Clean and deduplicate','destination':'output/result.jsonl'})
    def test_host_origin_token_and_asset_boundary(self):
        self.assertEqual(self.req('GET','/api/v1/nodes',auth=False)[0],401);self.assertEqual(self.req('GET','/api/v1/nodes',headers={'Host':'evil.test'})[0],403);self.assertEqual(self.req('POST','/api/v1/storage',DEFAULT,headers={'Origin':'https://evil.test'})[0],403);self.assertEqual(self.req('GET','/models.json')[0],404);self.assertEqual(self.req('GET','/')[0],200);self.assertEqual(self.req('GET','/app.js')[0],200)
    def test_specialised_template_catalogue_and_plan(self):
        choices=self.api('GET','/nodes')['objectives']
        cases={'Audit dataset quality':{'name':'Ada'},'Summarise event severity':{'severity':'ERROR'},'Calculate latency statistics':{'latency_ms':12},'Triage support tickets':{'ticket_id':'T-1','text':'Cannot sign in'},'Extract meeting actions':{'meeting_id':'M-1','text':'No actions'}}
        # A configured loopback provider is enough for graph validation; no inference is requested.
        (self.root/'models.json').write_text(json.dumps({'local-primary':{'base_url':'http://127.0.0.1:11434','model':'fixture','external':False,'structured':True}}))
        for objective,row in cases.items():
            self.assertIn(objective,choices)
            draft=self.api('POST','/plan',{'source':{'format':'inline','records':[row]},'objective':objective,'destination':'output/result.jsonl','model':'local-primary'})
            self.assertTrue(draft['pipeline']['local_only'])
            self.assertEqual(len(draft['positions']),len(draft['pipeline']['nodes']))
            self.api('POST','/validate',{'pipeline':draft['pipeline']})
    def test_intelligence_catalogue_and_plan(self):
        from agentic_pipeline.intelligence.catalog import SPECS
        choices=self.api('GET','/nodes')['objectives']
        (self.root/'models.json').write_text(json.dumps({'local-primary':{'base_url':'http://127.0.0.1:11434','model':'fixture','external':False,'structured':True}}))
        for spec in SPECS.values():
            self.assertIn(spec.title,choices)
            source=self.root/'input/intelligence.jsonl'
            source.write_text(json.dumps(spec.sample)+'\n')
            draft=self.api('POST','/plan',{'source':{'path':'input/intelligence.jsonl'},'objective':spec.title,'destination':'output/result.jsonl','model':'local-primary'})
            self.assertTrue(draft['pipeline']['local_only'])
            self.assertEqual(len(draft['positions']),len(draft['pipeline']['nodes']))
            self.api('POST','/validate',{'pipeline':draft['pipeline']})
        self.assertEqual(self.req('POST','/api/v1/plan',{'source':{'format':'inline','records':[{}]},'objective':spec.title,'destination':'output/result.jsonl','model':'local-primary'})[0],400)
    def test_workflow_save_validate_execute_preview(self):
        d=self.plan();self.api('POST','/validate',{'pipeline':d['pipeline']});self.api('POST','/workflows',{'name':'demo',**d});self.assertEqual(self.api('GET','/workflows'),['demo']);self.assertEqual(self.api('GET','/workflows/demo'),d);self.api('POST','/run',{'pipeline':d['pipeline']});deadline=time.monotonic()+10
        while self.server.service.status()['busy'] and time.monotonic()<deadline:time.sleep(.02)
        rid=self.api('GET','/status')['active'];r=self.api('GET','/runs/'+rid+'/status');self.assertEqual(r['status'],'completed');self.assertEqual((self.root/'output/result.jsonl').read_text(),' {"name":"A"}\n'.lstrip());a=self.api('GET','/artifacts')[0];digest=json.loads(a['artifact'])['digest'];self.assertIn('preview',self.api('GET','/artifacts/'+digest))
    def test_storage_and_memory_api(self):
        self.api('POST','/storage',{**DEFAULT,'memory':'json'});self.api('POST','/memory/set',{'scope':'project','key':'fact','value':'blue ocean'});self.assertEqual(self.api('POST','/memory/search',{'scope':'project','query':'ocean'})[0]['key'],'fact');self.api('POST','/storage',DEFAULT);self.assertFalse(self.api('POST','/memory/list',{'scope':'project'}));self.api('POST','/storage',{**DEFAULT,'memory':'json'});self.assertTrue(self.api('POST','/memory/list',{'scope':'project'}))
    def test_automation_configuration_api(self):
        d=self.plan();self.api('POST','/automations',{'name':'scheduled','pipeline':d['pipeline'],'minutes':15});self.api('POST','/automations/enable',{'name':'scheduled','enabled':True});self.assertEqual(self.api('GET','/automations')[0]['enabled'],1);self.api('POST','/automations/delete',{'name':'scheduled'});self.assertFalse(self.api('GET','/automations'))
    def test_invalid_paths_and_graphs(self):
        d=self.plan();d['pipeline']['nodes'][0]['depends_on']=['export'];self.assertEqual(self.req('POST','/api/v1/validate',{'pipeline':d['pipeline']})[0],400);self.assertEqual(self.req('POST','/api/v1/workflows',{'name':'../secret',**d})[0],400);self.assertEqual(self.req('POST','/api/v1/import',{'name':'bad.exe','content':'AA=='})[0],400)

class PlannerTests(unittest.TestCase):
    def test_constrained_multi_step_proposal(self):
        import asyncio
        from agentic_pipeline.planner import generate
        class Provider:
            async def chat(self,messages,**kwargs):
                self.messages=messages
                return {'message':{'content':json.dumps({'steps':[{'kind':'normalise','parents':[0],'objective':''},{'kind':'bundle','parents':[1],'objective':''},{'kind':'agent','parents':[2],'objective':'Summarise'}]})}}
        p=Provider();raw={'source':{'format':'inline','text':'PRIVATE INPUT'},'destination':'output/result.jsonl','model':'local-primary','instruction':'summarise feedback'}
        pipeline=asyncio.run(generate(p,raw));self.assertEqual([n.kind for n in pipeline.nodes],['input','normalise','bundle','agent','output']);self.assertNotIn('PRIVATE INPUT',str(p.messages));self.assertTrue(pipeline.local_only);self.assertEqual(pipeline.nodes[3].config['tools'],[])
    def test_reject_unsafe_or_forward_steps(self):
        import asyncio
        from agentic_pipeline.planner import generate
        class Provider:
            def __init__(self,step): self.step=step
            async def chat(self,*a,**k):return {'message':{'content':json.dumps({'steps':[self.step]})}}
        data={'source':{'format':'inline','text':'x'},'destination':'output/result.jsonl','model':'local-primary','instruction':'summarise feedback'}
        for step in ({'kind':'shell','parents':[0],'objective':''},{'kind':'agent','parents':[1],'objective':'x'}):
            with self.assertRaises(PipelineError):asyncio.run(generate(Provider(step),data))
    def test_journal_backup_is_consistent(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d));s.memory_set('project','key','value');s.backup_journal('output/journal.sqlite')
            with sqlite3.connect(Path(d)/'output/journal.sqlite') as db:self.assertEqual(db.execute('SELECT value FROM memory').fetchone()[0],'"value"')
            with self.assertRaises(FileExistsError):s.backup_journal('output/journal.sqlite')
            s.close()

# Confirm external-capable workflows cannot bypass the Studio acknowledgement.
def test_external_workflow_requires_confirmation(tmp_path):
    from agentic_pipeline.web_api import StudioService
    from agentic_pipeline.workflows import plan
    service=StudioService(tmp_path)
    p=plan({'format':'inline','text':'x'},'Convert format','output/x.jsonl').snapshot();p['local_only']=False
    with unittest.TestCase().assertRaisesRegex(PipelineError,'Confirm external'):
        service.request('POST','/run',{'pipeline':p})
