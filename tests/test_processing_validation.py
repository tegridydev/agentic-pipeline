"""Regression coverage for the lean execution paths and validation."""
import asyncio
import json
import tempfile
import sys
import time
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from agentic_pipeline import Engine, Pipeline, PipelineError
from agentic_pipeline.contracts import ConfigError, canonical, parse_json
from agentic_pipeline.agents import validate_agent
from agentic_pipeline.schemas import check_schema, validate
from agentic_pipeline.documents import xml_tree


class Core(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name); self.engine=Engine(self.root)
    async def asyncTearDown(self):
        self.engine.close(); self.temp.cleanup()
    def pipeline(self, *nodes):
        return Pipeline.parse({'id':'lean','nodes':list(nodes)})
    def source(self, name='a', rows=None):
        return {'id':name,'kind':'input','config':{'format':'inline','records':rows if rows is not None else [{'b':'é','a':1}]}}
    def output(self, deps=('a',), **kwargs):
        return {'id':'out','kind':'output','depends_on':list(deps),'config':{'path':'output/result.jsonl'},**kwargs}
    async def test_verified_fast_export_multiple_sources(self):
        rows=[{'b':'é','a':1},[1,2],None,{'n':3}]
        result=await self.engine.run(self.pipeline(self.source('a',rows[:2]),self.source('b',rows[2:]),self.output(('a','b'))))
        self.assertEqual(result['status'],'completed')
        self.assertEqual((self.root/'output/result.jsonl').read_bytes(),''.join(canonical(r)+'\n' for r in rows).encode())
    async def test_fast_path_does_not_bypass_input_schema(self):
        result=await self.engine.run(self.pipeline(self.source(rows=['text']),self.output(input_schema={'type':'object'})))
        self.assertEqual(result['status'],'failed'); self.assertFalse((self.root/'output/result.jsonl').exists())
    async def test_fast_path_checks_integrity(self):
        def corrupt(rid,node,event):
            if node=='a' and event=='node.completed':
                a=json.loads(self.engine.store.node_rows(rid)['a']['artifact']); path=self.engine.store.path(a['digest']); data=path.read_bytes(); path.write_bytes(data.replace(b'1',b'2'))
        self.engine.on_event=corrupt
        result=await self.engine.run(self.pipeline(self.source(),self.output()))
        self.assertEqual(result['status'],'failed'); self.assertFalse((self.root/'output/result.jsonl').exists())
    async def test_identity_reuse_preserves_logical_budget_and_lineage(self):
        result=await self.engine.run(self.pipeline(self.source(),{'id':'b','kind':'identity','depends_on':['a']}))
        self.assertEqual(result['status'],'completed'); nodes={r['id']:r for r in result['nodes']}
        a=json.loads(nodes['a']['artifact']); b=json.loads(nodes['b']['artifact'])
        self.assertEqual(a,b); self.assertEqual(json.loads(nodes['b']['sources']),[a['digest']]); self.assertEqual(result['counters']['records'],2)
    async def test_cancel_at_export_start(self):
        self.engine.on_event=lambda r,n,s:self.engine.request_cancel(r) if n=='out' and s=='node.running' else None
        result=await self.engine.run(self.pipeline(self.source(),self.output()))
        self.assertEqual(result['status'],'cancelled'); self.assertFalse((self.root/'output/result.jsonl').exists())
    async def test_streaming_html(self):
        text='x'*50000+' &amp; end'; (self.root/'page.html').write_text('<p>'+text+'</p><script>bad</script><b>ok</b>')
        p=self.pipeline({'id':'a','kind':'input','config':{'path':'page.html'}})
        result=await self.engine.run(p); self.assertEqual(result['status'],'completed')
        digest=json.loads(result['nodes'][0]['artifact'])['digest']; self.assertEqual(self.engine.read_artifact(digest),[{'text':text.replace('&amp;','&')},{'text':'ok'}])


class Validation(unittest.TestCase):
    def test_reject_nonfinite_and_duplicate_json(self):
        for raw in ('1e999','NaN','{"x":1,"x":2}'):
            with self.assertRaises(ConfigError): parse_json(raw)
        self.assertEqual(parse_json('  {"x":1.5} \n'),{'x':1.5})
    def test_agent_memory_query(self):
        cfg={'model':'fixture','objective':'Review','schema':{'type':'object'},'memory_scope':'project-a','memory_query':'alpha','memory_ranked':True}
        validate_agent(cfg)
        with self.assertRaises(ConfigError): validate_agent({**cfg,'memory_query':'x'*1001})
    def test_xml_security_and_namespaces(self):
        t=xml_tree(b'<x:root xmlns:x="urn:test"><x:a x:b="v">hello</x:a></x:root>')
        self.assertEqual(t[0].tag,'{urn:test}a'); self.assertEqual(t[0].attrib,{'{urn:test}b':'v'})
        with self.assertRaises(PipelineError): xml_tree(b'<!DOCTYPE a [<!ENTITY b "bad">]><a>&b;</a>')
    def test_numeric_and_property_bounds(self):
        validate(10**400,{'type':'number'})
        with self.assertRaises(PipelineError): validate(True,{'type':'number'})
        with self.assertRaises(ConfigError): check_schema({'type':'object','minProperties':2,'maxProperties':1})
