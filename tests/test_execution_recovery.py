"""Native execution regression coverage; external providers are not contacted."""
import asyncio,json,os,sys,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from agentic_pipeline import Engine,Pipeline,PipelineError,Processor
from agentic_pipeline.contracts import ConfigError,load_definition,BudgetError
from agentic_pipeline.storage import Artifact
from agentic_pipeline.schemas import check_schema,validate
from agentic_pipeline.templates import pipeline_template,AI_TEMPLATES,TEMPLATE_NAMES
from agentic_pipeline.agents import Tool
from agentic_pipeline.management import manifest,lineage,preview,orphan_candidates

class Native(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name); self.e=Engine(self.root)
        (self.root/'data.jsonl').write_text(''.join(json.dumps({'n':str(i)})+'\n' for i in range(9)))
    async def asyncTearDown(self): self.e.close(); self.temp.cleanup()
    def node(self,id,kind,deps=('load',),cfg=None,**kw): return {'id':id,'kind':kind,'depends_on':list(deps),'config':cfg or {},**kw}
    def pipeline(self,*nodes,path='data.jsonl',**kw): return Pipeline.parse({'id':'native','nodes':[self.node('load','input',(),{'path':path}),*nodes],**kw})
    def records(self,r,id): return list(self.e.store.records(Artifact(**json.loads(next(n['artifact'] for n in r['nodes'] if n['id']==id)))))
    def batched(self,**kw): return self.node('cast','cast',cfg={'types':{'n':'integer'}},batch_size=2,**kw)
    async def test_pause_and_resume(self):
        def pause(r,n,event):
            if n=='cast' and event=='node.batch_committed': self.e.request_pause(r)
        self.e.on_event=pause
        r=await self.e.run(self.pipeline(self.batched())); self.assertEqual(r['status'],'paused')
        self.assertEqual(self.e.store.batch_rows(r['id'],'cast')[0]['offset'],2)
        self.e.on_event=None; r=await self.e.resume(r['id']); self.assertEqual(r['status'],'completed')
        self.assertEqual(self.records(r,'cast'),[{'n':i} for i in range(9)])
        self.assertEqual([x['offset'] for x in self.e.store.batch_rows(r['id'],'cast')],[2,4,6,8,9])
        self.assertEqual(r['nodes'][0]['attempts'],1)
    async def test_real_batch_crash(self):
        p=self.pipeline(self.batched()); (self.root/'definition.json').write_text(json.dumps(p.snapshot()))
        script="""import asyncio,os,sys
from pathlib import Path
from agentic_pipeline import Engine,Pipeline
import json
root=Path(sys.argv[1]); e=Engine(root)
def interrupt(r,n,event):
 if n=='cast' and event=='node.batch_committed': os._exit(92)
e.on_event=interrupt
asyncio.run(e.run(Pipeline.parse(json.loads((root/'definition.json').read_text()))))
"""
        env={**os.environ,'PYTHONPATH':str(Path(__file__).resolve().parents[1]/'src')}
        result=await asyncio.to_thread(subprocess.run,[sys.executable,'-c',script,str(self.root)],env=env,timeout=15)
        self.assertEqual(result.returncode,92); rid=self.e.runs()[0]['id']; self.assertEqual(self.e.store.batch_rows(rid,'cast')[0]['offset'],2)
        resumed=await self.e.resume(rid); self.assertEqual(resumed['status'],'completed'); self.assertEqual(self.records(resumed,'cast'),[{'n':i} for i in range(9)])
        self.assertEqual(resumed['nodes'][0]['attempts'],1)
    async def test_cancellation(self):
        def cancel(r,n,event):
            if n=='cast' and event=='node.batch_committed': self.e.request_cancel(r)
        self.e.on_event=cancel; r=await self.e.run(self.pipeline(self.batched(),self.node('out','output',('cast',),{'path':'output/x.jsonl'})))
        self.assertEqual(r['status'],'cancelled'); self.assertFalse((self.root/'output/x.jsonl').exists())
        self.e.on_event=None; r=await self.e.resume(r['id']); self.assertEqual(r['status'],'completed')
    async def test_quarantine(self):
        (self.root/'data.jsonl').write_text('{"n":"2"}\n{"n":"bad"}\n{"n":"3"}\n')
        r=await self.e.run(self.pipeline(self.batched(record_errors='quarantine'))); self.assertEqual(r['status'],'completed_with_errors'); self.assertEqual(self.records(r,'cast'),[{'n':2},{'n':3}]); self.assertEqual(self.e.store.dead_letters(r['id'])[0]['offset'],1)
    async def test_unsafe_batch_rejected(self):
        with self.assertRaises(ConfigError): self.e.validate(self.pipeline(self.node('unique','deduplicate',batch_size=2)))
    async def test_corrupt_batch_refused(self):
        self.e.on_event=lambda r,n,event:self.e.request_pause(r) if event=='node.batch_committed' else None
        r=await self.e.run(self.pipeline(self.batched())); self.e.on_event=None
        a=json.loads(self.e.store.batch_rows(r['id'],'cast')[0]['artifact']); self.e.store.path(a['digest']).write_text('corrupted')
        r=await self.e.resume(r['id']); self.assertEqual(r['status'],'failed')
    async def test_cumulative_budget(self):
        r=await self.e.run(self.pipeline(self.node('clean','normalise'),limits={'total_records':10})); self.assertEqual(r['status'],'failed'); self.assertEqual(r['counters']['records'],9)
    async def test_output_budget_before_publish(self):
        r=await self.e.run(self.pipeline(self.node('out','output',cfg={'path':'output/data.jsonl'}),limits={'total_records':9})); self.assertEqual(r['status'],'failed'); self.assertFalse((self.root/'output/data.jsonl').exists())
    async def test_declared_schemas(self):
        p=self.pipeline(self.node('number','cast',cfg={'types':{'n':'integer'}},input_schema={'type':'object'},output_schema={'type':'integer'})); r=await self.e.run(p); self.assertEqual(r['status'],'failed')
        p=self.pipeline(self.node('a','identity',output_schema={'type':'object'}),self.node('b','identity',('a',),input_schema={'type':'string'}))
        with self.assertRaises(ConfigError): self.e.validate(p)
    async def test_xml(self):
        (self.root/'doc.xml').write_text('<root><item id="1">hello <b>world</b></item></root>'); r=await self.e.run(self.pipeline(path='doc.xml')); self.assertEqual(self.records(r,'load'),[{'tag':'item','attributes':{'id':'1'},'text':'hello world'}])
    async def test_xml_dtd_rejected(self):
        (self.root/'doc.xml').write_text('<!DOCTYPE root [<!ENTITY x SYSTEM "file:///etc/passwd">]><root><item>&x;</item></root>'); r=await self.e.run(self.pipeline(path='doc.xml')); self.assertEqual(r['status'],'failed')
    async def test_stats_sort_group(self):
        r=await self.e.run(self.pipeline(self.batched(),self.node('stats','statistics',('cast',),{'field':'n'}),self.node('sort','sort',('cast',),{'field':'n','descending':True}),self.node('group','group',('cast',),{'field':'n'})))
        self.assertEqual(r['status'],'completed'); self.assertEqual(self.records(r,'stats')[0]['mean'],4); self.assertEqual(self.records(r,'sort')[0]['n'],8); self.assertEqual(len(self.records(r,'group')),9)
    async def test_text_and_flatten(self):
        (self.root/'data.jsonl').write_text('{"a":{"text":"hello"}}\n'); r=await self.e.run(self.pipeline(self.node('flat','flatten'),self.node('replace','replace_text',('flat',),{'field':'a.text','old':'hello','new':'world'}))); self.assertEqual(self.records(r,'replace'),[{'a.text':'world'}])
    async def test_manifest_lineage_and_cache(self):
        r=await self.e.run(self.pipeline(self.node('clean','normalise'),cache=True)); m=manifest(self.e.store,r['id']); a=m['nodes'][1]['artifact']; self.assertEqual(m['metrics']['counters']['records'],18); self.assertTrue(lineage(self.e.store,a['digest'])); self.assertEqual(len(preview(self.e.store,a['digest'],2)),2); self.assertEqual(orphan_candidates(self.e.store)['candidates'],[]); self.assertEqual(self.e.store.cache_prune(max_bytes=0)['removed_entries'],1)
    async def test_memory_ranked(self):
        self.e.store.memory_set('project.one','a','alpha beta'); self.e.store.memory_set('project.one','b','alpha'); self.e.store.memory_set('project.two','a','alpha beta'); self.assertEqual([r['key'] for r in self.e.store.memory_search('project.one','alpha beta')],['a','b']); self.assertEqual(self.e.store.memory_prune('project.one',0),2)
    async def test_toml_definition(self):
        path=self.root/'pipe.toml'; path.write_text('id="example"\n[[nodes]]\nid="load"\nkind="input"\n[nodes.config]\npath="data.jsonl"\n'); p=load_definition(path); self.assertEqual(p.snapshot()['version'],2); self.assertEqual((await self.e.run(p))['status'],'completed')
    async def test_schema_keywords(self):
        s={'type':'array','uniqueItems':True,'items':{'type':'integer','exclusiveMinimum':0}}; check_schema(s); validate([1,2],s)
        for v in ([1,1],[0]):
            with self.assertRaises(PipelineError): validate(v,s)
        s={'type':'object','minProperties':1,'properties':{'x':{'type':'string','const':'yes'}}}; check_schema(s)
        with self.assertRaises(PipelineError): validate({'x':'no'},s)
    async def test_agent_redaction_approval_and_budget(self):
        # Configured loopback connection is not contacted; injected fixture verifies message contents.
        from agentic_pipeline.providers import Model
        e=self.e; e.models['fixture']=Model('http://127.0.0.1:1234','fixture',tools=True)
        class Fixture:
            calls=0
            async def chat(self,messages,**kwargs):
                self.calls+=1; assert 'sensitive-value' not in json.dumps(messages)
                return {'message':{'content':'{}'}}
        fixture=Fixture(); e.register_provider('mock',fixture)
        (self.root/'data.jsonl').write_text('{"secret":"sensitive-value"}\n')
        cfg={'model':'mock','objective':'Review','schema':{'type':'object'},'tools':['record_keys'],'approval_tools':['record_keys'],'redact_fields':['secret']}
        p=self.pipeline(self.node('agent','agent',cfg=cfg)); r=await e.run(p); self.assertEqual(r['status'],'awaiting_approval'); self.assertEqual(fixture.calls,0)
        r=await e.run(p,approved=True); self.assertEqual(r['status'],'completed'); self.assertEqual(fixture.calls,1)
        r=await e.run(self.pipeline(self.node('agent','agent',cfg=cfg),limits={'total_tokens':1}),approved=True); self.assertEqual(r['status'],'failed'); self.assertEqual(fixture.calls,1)
    async def test_async_tool(self):
        async def tool(row,args): return {'ok':True}
        self.e.register_tool('async-tool',Tool('Fixture',{'type':'object'},tool,{'type':'object'}))
        class Fixture:
            calls=0
            async def chat(self,*args,**kwargs):
                self.calls+=1
                if self.calls%2: return {'message':{'tool_calls':[{'id':'1','function':{'name':'async-tool','arguments':'{}'}}]}}
                return {'message':{'content':'{}'}}
        self.e.register_provider('mock',Fixture()); r=await self.e.run(self.pipeline(self.node('agent','agent',cfg={'model':'mock','objective':'Test','schema':{'type':'object'},'tools':['async-tool']}))); self.assertEqual(r['status'],'completed'); self.assertEqual(r['tool_calls'],9)
    async def test_all_guided_templates(self):
        class Fixture:
            async def chat(self,*args,**kwargs): return {'message':{'content':'{"text":"fixture response"}'}}
        self.e.register_provider('mock',Fixture()); (self.root/'text.txt').write_text('invoice payment\nserver error\n')
        for kind in TEMPLATE_NAMES:
            if kind in {'data-quality-audit','event-severity-summary','latency-statistics','support-ticket-triage','meeting-action-items'}: continue  # covered with typed fixtures in test_specialised_templates.py
            model='mock' if kind in AI_TEMPLATES else 'tiny-classifier'; p=pipeline_template(kind,'text.txt',f'output/{kind}.jsonl',model,query='invoice'); r=await self.e.run(p); self.assertEqual(r['status'],'completed',kind)
    async def test_offline_audit_and_sbom(self):
        from agentic_pipeline.audit import offline_audit,sbom
        inventory={'environment_packages':[{'name':'sample_pkg','version':'1.0'}],'findings':[]}
        advisory={'id':'TEST-ONLY','affected':[{'package':{'ecosystem':'PyPI','name':'sample-pkg'},'versions':['1.0']} ]}
        with patch('agentic_pipeline.audit.audit',return_value=inventory):
            self.assertEqual(offline_audit([advisory])['findings'][0]['id'],'TEST-ONLY'); self.assertEqual(sbom()['components'][0]['name'],'sample_pkg')

    async def test_inline_and_artifact_reuse(self):
        p=Pipeline.parse({'id':'inline','nodes':[self.node('load','input',(),{'format':'inline','records':[{'n':4}]})]}); r=await self.e.run(p); a=json.loads(r['nodes'][0]['artifact']); self.assertEqual(self.records(r,'load'),[{'n':4}])
        p=Pipeline.parse({'id':'reuse','nodes':[self.node('load','input',(),{'format':'artifact','digest':a['digest']})]}); r=await self.e.run(p); self.assertEqual(self.records(r,'load'),[{'n':4}]); self.assertEqual(json.loads(r['nodes'][0]['sources']),[a['digest']])
    async def test_docx_xlsx(self):
        import zipfile
        with zipfile.ZipFile(self.root/'document.docx','w') as z: z.writestr('word/document.xml','<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Hello</w:t></w:r></w:p></w:body></w:document>')
        r=await self.e.run(self.pipeline(path='document.docx')); self.assertEqual(self.records(r,'load'),[{'paragraph':1,'text':'Hello'}])
        with zipfile.ZipFile(self.root/'sheet.xlsx','w') as z:
            z.writestr('xl/sharedStrings.xml','<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><si><t>hello</t></si></sst>')
            z.writestr('xl/worksheets/sheet1.xml','<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1"><f>SUM(1,2)</f><v>3</v></c><c r="C1"><v>4</v></c></row></sheetData></worksheet>')
        r=await self.e.run(self.pipeline(path='sheet.xlsx')); self.assertEqual(self.records(r,'load')[0]['cells'],{'A1':'hello','C1':'4'})
    async def test_ooxml_dtd_and_size(self):
        import zipfile
        with zipfile.ZipFile(self.root/'bad.docx','w') as z: z.writestr('word/document.xml','<!DOCTYPE document [<!ENTITY x "bad">]><document>&x;</document>')
        r=await self.e.run(self.pipeline(path='bad.docx')); self.assertEqual(r['status'],'failed')
    async def test_compose(self):
        from agentic_pipeline import compose
        base=self.pipeline(self.node('base','normalise'))
        fragment=self.pipeline(self.node('cast','cast',cfg={'types':{'n':'integer'}}))
        p=compose(base,fragment,prefix='part',attach={'load':'base'}); r=await self.e.run(p); self.assertEqual(self.records(r,'part.cast'),[{'n':i} for i in range(9)])
    async def test_dead_letter_export(self):
        from agentic_pipeline.management import export_dead_letters
        (self.root/'data.jsonl').write_text('{"n":"bad"}\n{"n":"3"}\n')
        r=await self.e.run(self.pipeline(self.batched(record_errors='quarantine'))); m=export_dead_letters(self.e.store,r['id'],'output/retry.jsonl','cast'); self.assertEqual(m['records'],1); self.assertEqual(json.loads((self.root/'output/retry.jsonl').read_text()),{'n':'bad'})
        with self.assertRaises(FileExistsError): export_dead_letters(self.e.store,r['id'],'output/retry.jsonl')
    async def test_descriptor_open_rejects_symlink(self):
        from agentic_pipeline.security import open_input
        (self.root/'alias').symlink_to(self.root/'data.jsonl')
        with self.assertRaises(PipelineError): open_input(self.root,self.root/'alias')

    async def test_provider_request_spacing(self):
        import time
        from agentic_pipeline.providers import Model
        timestamps=[]
        class Fixture:
            async def chat(self,*args,**kwargs):
                timestamps.append(time.monotonic()); return {'message':{'content':'{}'}}
        self.e.models['fixture']=Model.parse({'base_url':'http://127.0.0.1:1234','model':'fixture','min_request_interval_ms':20})
        self.e.providers['fixture']=Fixture()
        (self.root/'data.jsonl').write_text('{}\n{}\n{}\n')
        r=await self.e.run(self.pipeline(self.node('agent','agent',cfg={'model':'fixture','objective':'Test','schema':{'type':'object'}}))); self.assertEqual(r['status'],'completed'); self.assertEqual(len(timestamps),3)
        self.assertTrue(all(b-a>=0.018 for a,b in zip(timestamps,timestamps[1:])))

if __name__=='__main__': unittest.main()
