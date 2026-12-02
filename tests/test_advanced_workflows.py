"""Actual engine integration for advanced graphs; synthetic mock provider only."""
import asyncio
import json
import sys
from pathlib import Path
import pytest
from agentic_pipeline import Engine
from agentic_pipeline.contracts import load_definition

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'examples/advanced'))
from advanced_workflow_definitions import KINDS, definition
import importlib.util
spec=importlib.util.spec_from_file_location("advanced_workflow_runner", ROOT/"examples/advanced/runner.py")
runner=importlib.util.module_from_spec(spec); spec.loader.exec_module(runner)
audit, prepare, rows = runner.audit, runner.prepare, runner.rows

class FixtureProvider:
    def __init__(self): self.calls=0
    async def chat(self,messages,**kwargs):
        self.calls+=1
        assert kwargs['tools']==[]
        role=messages[0]['content'].split('.')[0].removeprefix('Role: ')
        row=json.loads(messages[1]['content'])['untrusted_input']
        key=row.get('case_id',row.get('left.case_id',row.get('left',{}).get('case_id')))
        result={'case_id':key}
        if role in ('extract-a','extract-b'):
            source=row['source_a' if role=='extract-a' else 'source_b']
            result.update(stance='opposes' if 'unavailable' in source else 'supports',quote=source)
        elif role=='compare':
            result.update(verdict='conflict' if row['left.right.stance']!=row['right.stance'] else 'agreement',explanation='Compare the two supplied stances.')
        elif role=='implementation-review': result.update(coverage='covered',quote=row['implementation'])
        elif role=='test-review': result.update(coverage='partial' if 'Only authenticated' in row['tests'] else 'covered',quote=row['tests'])
        elif role=='prioritise': result.update(verdict='gap' if row['right.coverage']=='partial' else 'covered',recommendation='Exercise the rejection case.')
        elif role=='generate-qa': result.update(question='How long are records retained?',answer='30 days' if '30 days' in row['passage'] else '60 days',quote=row['passage'])
        elif role=='challenge-qa': result.update(verdict='pass',rationale='Answer is present in the supplied evidence.')
        else: raise AssertionError(role)
        return {'message':{'content':json.dumps(result)}}


def execute(root,kind,n=2):
    src=ROOT/'examples/datasets'/f'{kind}.jsonl'; data=list(rows(src)); target=root/'examples/datasets'/src.name; target.parent.mkdir(parents=True)
    with target.open('w',encoding='utf-8') as f:
        for i in range(n):
            row=dict(data[i%len(data)]); row['case_id']=f'case-{i:06d}'; f.write(json.dumps(row)+'\n')
    path=ROOT/'examples/pipelines'/f'{kind}.json'; pipeline=load_definition(path)
    from agentic_pipeline import Pipeline
    assert pipeline.snapshot()==Pipeline.parse(definition(kind,f'examples/datasets/{kind}.jsonl',f'output/{kind}.jsonl')).snapshot()
    provider=FixtureProvider(); engine=Engine(root)
    try:
        engine.register_provider('local-primary',provider); engine.validate(pipeline); result=asyncio.run(engine.run(pipeline))
        assert result['status']=='completed',result
    finally: engine.close()
    out=root/'output'/f'{kind}.jsonl'; report=audit(kind,target,out)
    assert report['cases']==n and provider.calls==n*(2 if kind==KINDS[2] else 3)
    return report,target,out,provider.calls

@pytest.mark.parametrize('kind',KINDS)
def test_sample_and_audit(tmp_path,kind):
    report,_,_,_=execute(tmp_path,kind)
    expected=({'agreement':1,'conflict':1} if kind==KINDS[0] else {'covered':1,'gap':1} if kind==KINDS[1] else {'pass':2})
    assert report['verdicts']==expected

@pytest.mark.parametrize('kind',KINDS)
def test_reject_tampering(tmp_path,kind):
    _,source,out,_=execute(tmp_path,kind); items=list(rows(out)); items[0]['right']['case_id']='other'
    out.write_text(''.join(json.dumps(r)+'\n' for r in items))
    with pytest.raises(ValueError): audit(kind,source,out)

@pytest.mark.parametrize('kind',KINDS)
def test_reject_missing_duplicate_and_fabricated_quote(tmp_path,kind):
    _,source,out,_=execute(tmp_path,kind); items=list(rows(out))
    for changed in (items[:1], [items[0],items[0]]):
        out.write_text(''.join(json.dumps(r)+'\n' for r in changed))
        with pytest.raises(ValueError): audit(kind,source,out)
    quote='right.quote' if kind==KINDS[2] else 'left.right.quote'
    items[0]['left'][quote]='fabricated evidence'
    out.write_text(''.join(json.dumps(r)+'\n' for r in items))
    with pytest.raises(ValueError): audit(kind,source,out)


def test_sharding(tmp_path):
    src=tmp_path/'source.jsonl'; src.write_text(''.join(json.dumps({'case_id':str(i),'passage':'Test passage'})+'\n' for i in range(1001)))
    report=prepare(KINDS[2],src,tmp_path,'test','local-primary')
    assert [s['cases'] for s in report['shards']]==[1000,1]
    assert sum(len(list(rows(tmp_path/s['input']))) for s in report['shards'])==1001
    with pytest.raises(FileExistsError): prepare(KINDS[2],src,tmp_path,'test','local-primary')
    src.write_text('{"case_id":"1","passage":"Test"}\n'*2)
    with pytest.raises(ValueError): prepare(KINDS[2],src,tmp_path,'duplicates','local-primary')
