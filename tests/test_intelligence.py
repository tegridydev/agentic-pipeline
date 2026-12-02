"""Native engine execution and independent audit for all ten domain templates."""
import asyncio
import copy
import json
from pathlib import Path
import pytest
from agentic_pipeline import Engine, Pipeline, PipelineError
from agentic_pipeline.intelligence.catalog import SPECS, definition
from agentic_pipeline.intelligence.campaigns import audit, prepare, audit_campaign, rows
from agentic_pipeline.intelligence.reporting import report

ROOT=Path(__file__).resolve().parents[1]


class FixtureProvider:
    def __init__(self,kind): self.spec=SPECS[kind];self.calls=0
    async def chat(self,messages,**kwargs):
        self.calls+=1
        assert kwargs['tools']==[]
        row=json.loads(messages[1]['content'])['untrusted_input']
        if messages[0]['content'].startswith('Role: specialist.'):
            result=copy.deepcopy(self.spec.expected);result['case_id']=row['case_id']
        else:
            result={'case_id':row['left']['case_id'],'verdict':'pass','rationale':'Synthetic contract fixture only.'}
        return {'message':{'content':json.dumps(result)}}


def execute(root,kind,count=2):
    spec=SPECS[kind];source=root/'input.jsonl';source.write_text(''.join(json.dumps(dict(spec.sample,case_id=f'case-{i}'))+'\n' for i in range(count)))
    graph=definition(kind,'input.jsonl','output/report.jsonl');engine=Engine(root);provider=FixtureProvider(kind)
    try:
        engine.register_provider('local-primary',provider);pipeline=Pipeline.parse(graph);engine.validate(pipeline)
        result=asyncio.run(engine.run(pipeline));assert result['status']=='completed',result
    finally:engine.close()
    output=root/'output/report.jsonl'
    assert provider.calls==count*2
    return source,output,provider.calls


@pytest.mark.parametrize('kind',SPECS)
def test_native_template(tmp_path,kind):
    raw=json.loads((ROOT/'examples/pipelines'/f'{kind}.json').read_text())
    assert raw==definition(kind,f'examples/datasets/{kind}.jsonl',f'output/{kind}.jsonl')
    source,output,_=execute(tmp_path,kind)
    assert audit(kind,source,output)['cases']==2
    assert report(kind,source,output)['derived']
    original=list(rows(output)); original[0]['right']['case_id']='forged'
    output.write_text(''.join(json.dumps(x)+'\n' for x in original))
    with pytest.raises(PipelineError):audit(kind,source,output)


@pytest.mark.parametrize('kind',SPECS)
def test_source_tampering(tmp_path,kind):
    source,output,_=execute(tmp_path,kind)
    original=list(rows(output));original[0]['left']['left.case_id']='forged'
    output.write_text(''.join(json.dumps(x)+'\n' for x in original))
    with pytest.raises(PipelineError):audit(kind,source,output)


def test_shards_and_campaign(tmp_path):
    kind='knowledge-graph-construction';spec=SPECS[kind];src=tmp_path/'input.jsonl'
    src.write_text(''.join(json.dumps(dict(spec.sample,case_id=f'case-{i}'))+'\n' for i in range(5)))
    manifest=prepare(kind,src,tmp_path,'demo',shard_size=2)
    assert [x['cases'] for x in manifest['shards']]==[2,2,1]
    engine=Engine(tmp_path);provider=FixtureProvider(kind)
    try:
        engine.register_provider('local-primary',provider)
        for shard in manifest['shards']:
            p=Pipeline.parse(json.loads((tmp_path/shard['pipeline']).read_text()))
            assert asyncio.run(engine.run(p))['status']=='completed'
    finally:engine.close()
    path='output/intelligence-prepared/demo/manifest.json'
    assert audit_campaign(tmp_path,path)['cases']==5
    with pytest.raises((FileExistsError,PipelineError)):prepare(kind,src,tmp_path,'demo',shard_size=2)
    (tmp_path/manifest['shards'][0]['input']).write_text('changed')
    with pytest.raises(PipelineError):audit_campaign(tmp_path,path)


@pytest.mark.parametrize('kind,field,value',[
    ('multilingual-localisation','translation','Bonjour.'),
    ('universal-entity-resolution','left_quote','fabricated'),
    ('intelligent-schema-harmonisation','source_field','other'),
    ('knowledge-graph-construction','claims',[{'subject':'fake','predicate':'uses','object':'SQLite','polarity':'asserted','quote':'Atlas uses SQLite for storage.'}]),
    ('research-discovery-engine','quote','fabricated'),
    ('digital-archive-intelligence','date_text','tomorrow'),
    ('market-intelligence-observatory','company','fake company'),
    ('business-opportunity-intelligence','evidence','fabricated'),
    ('repository-intelligence','findings',[{'category':'tests','severity':'low','evidence':'fabricated','hypothesis':'h','verification':'v'}]),
    ('technical-documentation-factory','symbol','invented'),
])
def test_domain_audit(kind,field,value):
    spec=SPECS[kind];candidate=dict(spec.expected,**{field:value})
    with pytest.raises(PipelineError):spec.validate_evidence(spec.sample,candidate)
