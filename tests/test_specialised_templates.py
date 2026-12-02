"""Exercise the shipped templates against real engine artifacts, with local mock AI only."""
import asyncio
import json
import shutil
from pathlib import Path

import pytest
from agentic_pipeline import Engine, Pipeline
from agentic_pipeline.contracts import ConfigError, load_definition
from agentic_pipeline.templates import AI_TEMPLATES, TEMPLATE_NAMES, pipeline_template
from agentic_pipeline.workflows import OBJECTIVES, plan

ROOT = Path(__file__).resolve().parents[1]
KINDS = ('data-quality-audit', 'event-severity-summary', 'latency-statistics',
         'support-ticket-triage', 'meeting-action-items')


class FixtureProvider:
    """No model/network calls: return known synthetic classifications and actions."""
    def __init__(self):
        self.calls = 0

    async def chat(self, messages, **kwargs):
        self.calls += 1
        assert kwargs['tools'] == []
        record = json.loads(messages[1]['content'])['untrusted_input']
        if 'ticket_id' in record:
            assert set(record) == {'ticket_id', 'text'}
            if record['ticket_id'] == 'T-101':
                output = {'ticket_id':'T-101','category':'access','impact':'individual','urgency':'high','summary':'Cannot sign in','evidence':'Only my account is affected.'}
            else:
                output = {'ticket_id':'T-102','category':'billing','impact':'unknown','urgency':'unknown','summary':'Unexpected charge','evidence':'unexpected charge'}
        else:
            assert set(record) == {'meeting_id', 'text'}
            actions = [{'task':'Publish release notes','owner':'Ada','due_date':'Friday','evidence':'Ada agreed to publish the release notes by Friday.'},
                       {'task':'Review tests','owner':'Lin','due_date':'','evidence':'Lin agreed to review the tests.'}] if record['meeting_id']=='M-101' else []
            output = {'meeting_id':record['meeting_id'],'actions':actions}
        return {'message':{'content':json.dumps(output)}}


def run_pipeline(root, pipeline, provider=None):
    engine = Engine(root)
    try:
        if provider: engine.register_provider('local-primary',provider)
        engine.validate(pipeline)
        result = asyncio.run(engine.run(pipeline))
        return result
    finally:
        engine.close()


@pytest.mark.parametrize('kind', KINDS)
def test_shipped_examples_and_planner(tmp_path, kind):
    fixture = ROOT/'examples/datasets'/f'{kind}.jsonl'
    path = tmp_path/'examples/datasets'/fixture.name
    path.parent.mkdir(parents=True)
    shutil.copyfile(fixture,path)
    pipeline = load_definition(ROOT/'examples/pipelines'/f'{kind}.json')
    assert kind in TEMPLATE_NAMES and pipeline.local_only
    model = 'local-primary' if kind in AI_TEMPLATES else 'tiny-classifier'
    objective = next(label for label,key in OBJECTIVES.items() if key==kind)
    guided = plan({'path':str(path.relative_to(tmp_path))},objective,f'output/{kind}.jsonl',model=model,name=kind)
    assert guided.snapshot() == pipeline.snapshot()
    provider = FixtureProvider() if kind in AI_TEMPLATES else None
    result = run_pipeline(tmp_path,pipeline,provider)
    assert result['status']=='completed', result
    output = [json.loads(line) for line in (tmp_path/'output'/f'{kind}.jsonl').read_text().splitlines()]
    if kind == 'data-quality-audit':
        raw,clean = [item['record'] for item in output[0]['evidence']]
        assert raw['raw_records']==4 and clean['unique_records']==3
        assert raw['raw_fields']['team']['missing']==2
        assert clean['unique_fields']['team']['missing']==2
    elif kind == 'event-severity-summary':
        assert output == [{'value':'ERROR','count':3},{'value':'INFO','count':1},{'value':'WARN','count':1}]
    elif kind == 'latency-statistics':
        assert output[0] == {'count':5,'mean':30,'median':30,'population_stdev':pytest.approx(14.1421356237),'min':10,'max':50}
    elif kind == 'support-ticket-triage':
        assert [r['category'] for r in output]==['access','billing']
        assert output[1]['urgency']=='unknown' and provider.calls==2
    else:
        assert output[0]['actions'][0]['owner']=='Ada'
        assert output[0]['actions'][1]['due_date']==''
        assert output[1]['actions']==[] and provider.calls==2


@pytest.mark.parametrize('kind,record', [
    ('event-severity-summary',{'severity':'unmapped'}),
    ('latency-statistics',{'latency_ms':-1}),
    ('latency-statistics',{'latency_ms':'20'}),
    ('support-ticket-triage',{'text':'Missing ID'}),
    ('meeting-action-items',{'meeting_id':'M-1','text':''}),
])
def test_reject_invalid_input_before_export(tmp_path,kind,record):
    model = 'local-primary' if kind in AI_TEMPLATES else 'tiny-classifier'
    objective=next(label for label,key in OBJECTIVES.items() if key==kind)
    p=plan({'format':'inline','records':[record]},objective,'output/result.jsonl',model=model)
    provider=FixtureProvider() if kind in AI_TEMPLATES else None
    result=run_pipeline(tmp_path,p,provider)
    assert result['status']=='failed'
    assert not (tmp_path/'output/result.jsonl').exists()
    if provider: assert provider.calls==0


@pytest.mark.parametrize('kind',['support-ticket-triage','meeting-action-items'])
def test_ai_requires_instruction_following_model(kind):
    with pytest.raises(ConfigError):
        pipeline_template(kind,'input/data.jsonl','output/result.jsonl')


def test_invalid_ai_output_fails_closed(tmp_path):
    class InvalidProvider:
        async def chat(self,*args,**kwargs):
            return {'message':{'content':'{"ticket_id":"T-101","category":"invented"}'}}
    p=plan({'format':'inline','records':[{'ticket_id':'T-101','text':'Example'}]},'Triage support tickets','output/result.jsonl',model='local-primary')
    assert run_pipeline(tmp_path,p,InvalidProvider())['status']=='failed'
    assert not (tmp_path/'output/result.jsonl').exists()


def test_agent_tool_request_denied(tmp_path):
    class UnexpectedToolProvider:
        async def chat(self,*args,**kwargs):
            assert kwargs['tools']==[]
            return {'message':{'tool_calls':[{'id':'1','function':{'name':'record_keys','arguments':'{}'}}]}}
    p=plan({'format':'inline','records':[{'ticket_id':'T-1','text':'Untrusted content'}]},'Triage support tickets','output/result.jsonl',model='local-primary')
    assert run_pipeline(tmp_path,p,UnexpectedToolProvider())['status']=='failed'
    assert not (tmp_path/'output/result.jsonl').exists()


def test_only_projected_fields_reach_model(tmp_path):
    p=plan({'format':'inline','records':[{'ticket_id':'T-101','text':'Cannot sign in','unused':'SYNTHETIC-NOT-FOR-MODEL'}]},'Triage support tickets','output/result.jsonl',model='local-primary')
    class CheckingProvider(FixtureProvider):
        async def chat(self,messages,**kwargs):
            assert 'SYNTHETIC-NOT-FOR-MODEL' not in json.dumps(messages)
            return await super().chat(messages,**kwargs)
    assert run_pipeline(tmp_path,p,CheckingProvider())['status']=='completed'
