import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from agentic_pipeline import Engine, Pipeline, PipelineError
from agentic_pipeline.workflows import plan, GraphDraft, import_file
from agentic_pipeline.automation import Automations

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name); (self.root/'input').mkdir(); self.e=Engine(self.root)
    def tearDown(self): self.e.close(); self.temp.cleanup()
    def test_graph_edit_and_execute(self):
        p=plan({'format':'inline','records':[{'name':' A '},{'name':'A'}]},'Clean and deduplicate','output/result.jsonl'); g=GraphDraft(p)
        added=g.add('identity',{}); g.disconnect('unique','export'); g.connect('unique',added); g.connect(added,'export')
        with self.assertRaises(PipelineError):g.connect(added,'clean')
        with self.assertRaises(PipelineError):g.connect('export','clean')
        self.assertEqual(len(g.layout()),5); self.e.validate(g.pipeline()); result=asyncio.run(self.e.run(g.pipeline())); self.assertEqual(result['status'],'completed'); self.assertEqual((self.root/'output/result.jsonl').read_text(),'{"name":"A"}\n')
        g.remove(added); self.assertNotIn(added,g.get('export')['depends_on'])
    def test_custom_plan_and_inline_formats(self):
        p=plan({'format':'inline','text':'one\ntwo'},'Custom objective','output/report.md',model='local-primary',instruction='Summarise evidence',scope='Whole collection'); self.assertEqual([n.kind for n in p.nodes],['input','bundle','agent','output']); self.assertTrue(p.local_only); self.assertEqual(p.nodes[2].config['tools'],[])
        with self.assertRaises(PipelineError):plan({'format':'inline','text':'test'},'Custom objective','output/report.md',instruction='Summarise')
    def test_import_file(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'data.csv';p.write_text('x\n1\n'); rel=import_file(self.root,p); self.assertEqual((self.root/rel).read_text(),p.read_text()); self.assertNotEqual(rel,import_file(self.root,p))
            with self.assertRaises(PipelineError):import_file(self.root,p,max_bytes=1)
            link=Path(d)/'link.csv';link.symlink_to(p)
            with self.assertRaises(PipelineError):import_file(self.root,link)

class AutomationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name); (self.root/'input').mkdir(); self.a=Automations(self.root)
        self.p=plan({'format':'inline','records':[{'x':1}]},'Convert format','output/result.jsonl')
    def tearDown(self): self.a.close(); self.temp.cleanup()
    def test_interval_persist_and_unique_outputs(self):
        self.a.add('scheduled',self.p,minutes=15,now=0); self.a.tick(1000); self.assertFalse(self.a.attempts()); self.a.enable('scheduled',True); self.a.tick(900); self.a.tick(901); self.assertEqual(len(self.a.attempts()),1)
        self.a.close(); self.a=Automations(self.root); self.a.tick(1800); self.assertEqual(len(self.a.attempts()),2); self.assertEqual(len(list((self.root/'output').glob('*.jsonl'))),2); self.assertTrue(all(r['status']=='completed' for r in self.a.attempts()))
        self.a.enable('scheduled',False); self.a.tick(2700); self.assertEqual(len(self.a.attempts()),2)
    def test_folder_baseline_and_stable_new_file(self):
        folder=self.root/'input'; (folder/'existing.csv').write_text('x\n0\n'); self.a.add('watch',self.p,mode='folder',folder='input',pattern='*.csv',input_id='input',now=0); self.a.enable('watch',True); self.a.tick(0); self.assertFalse(self.a.attempts())
        file=folder/'new.csv';file.write_text('x\n1\n');self.a.tick(5); self.assertFalse(self.a.attempts());file.write_text('x\n12\n');self.a.tick(10);self.assertFalse(self.a.attempts());self.a.tick(15);self.a.tick(20); self.assertEqual(len(self.a.attempts()),1); self.assertEqual(self.a.attempts()[0]['source'],'input/new.csv');self.assertEqual(next((self.root/'output').glob('*.jsonl')).read_text(),'{"x":"12"}\n')
    def test_interrupted_not_replayed_and_unsafe_rejected(self):
        self.a.add('job',self.p,now=0); self.a.enable('job',True)
        with self.a.db:self.a.db.execute("INSERT INTO automation_attempts VALUES('x','job',NULL,0,'running',NULL)")
        self.a.tick(1); self.assertEqual(self.a.attempts()[0]['status'],'interrupted');self.assertEqual(len(self.a.attempts()),1)
        raw=self.p.snapshot();raw['local_only']=False
        with self.assertRaises(PipelineError):self.a.add('unsafe',Pipeline.parse(raw))
        with self.assertRaises(PipelineError):self.a.add('bad',self.p,mode='folder',folder='output',input_id='input')
