"""Paired local-model evaluation: direct inference versus engine validation/repair.

Synthetic tasks are shared across conditions. A successful experiment means
measurements were recorded, not that any model is more accurate. No downloads.
"""
from __future__ import annotations
import argparse
import asyncio
import json
from pathlib import Path
import platform
import sys
import tempfile
import time
from collections import defaultdict
from statistics import median

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from agentic_pipeline import Engine, Pipeline, __version__
from agentic_pipeline.contracts import canonical, parse_json, PipelineError
from agentic_pipeline.pipelinebench import cases
from agentic_pipeline.providers import Model, make_provider
from agentic_pipeline.schemas import validate
from agentic_pipeline.setup import model_config
from agentic_pipeline.prompting import agent_messages
from agentic_pipeline.runtime_security import report as runtime_report


def usage_only(value):
    return {k:v for k,v in value.items() if k in ('prompt_tokens','completion_tokens','total_tokens') and type(v) is int and 0<=v<=10**9}


def messages(case):
    # The synthetic evaluation task is trusted developer-authored text. No
    # real document or user data is elevated into the instruction channel.
    return agent_messages(case.prompt, case.schema, {'untrusted_input': {'case_id': case.id}})


async def direct(provider, case):
    response=await provider.chat(messages(case),tools=[],schema=case.schema,max_tokens=512)
    msg=response['message']; valid=False; correct=False
    if not msg.get('tool_calls'):
        try:
            parsed=parse_json(msg['content']);validate(parsed,case.schema)
            valid=True;correct=canonical(parsed)==canonical(case.expected)
        except (PipelineError,ValueError,TypeError,KeyError): pass
    return {'correct':correct,'schema_valid':valid,'requests':1,'usage':usage_only(response.get('usage',{}))}


async def orchestrated(engine, name, case, repairs):
    workflow=Pipeline.parse({'id':'paired-evaluation','version':2,'local_only':True,'cache':False,
        'limits':{'concurrency':1,'model_requests':repairs+1,'tool_calls':0,'output_tokens':512},'nodes':[
            {'id':'load','kind':'input','config':{'format':'inline','records':[{'case_id':case.id}]}},
            {'id':'answer','kind':'agent','depends_on':['load'],'config':{'model':name,'objective':case.prompt,'schema':case.schema,'tools':[],'iterations':repairs+1,'repairs':repairs}},
            {'id':'check','kind':'validate','depends_on':['answer'],'config':{'schema':case.schema}}]})
    result=await engine.run(workflow)
    manifest=engine.manifest(result['id']); valid=result['status']=='completed'; correct=False
    if valid:
        from agentic_pipeline.storage import Artifact
        row=next(n for n in manifest['nodes'] if n['id']=='check')
        values=list(engine.store.records(Artifact(**row['artifact'])))
        correct=len(values)==1 and canonical(values[0])==canonical(case.expected)
    return {'correct':correct,'schema_valid':valid,'requests':result['model_calls'],
            'usage':usage_only(manifest['metrics']['reported_token_usage']),'run_status':result['status']}


async def evaluate(name, raw, selected):
    model=Model.parse(raw)
    if model.external: raise ValueError('Only configured local models are permitted')
    provider=make_provider(model); rows=[]
    with tempfile.TemporaryDirectory(prefix='agentic-paired-') as directory:
        engine=Engine(Path(directory),{name:raw})
        try:
            for i,case in enumerate(selected):
                # Rotate condition order to reduce systematic warmup effects.
                conditions=['direct','pipeline_no_repair','pipeline_repair']
                conditions=conditions[i%3:]+conditions[:i%3]
                for condition in conditions:
                    started=time.perf_counter()
                    try:
                        result=await direct(provider,case) if condition=='direct' else await orchestrated(engine,name,case,int(condition=='pipeline_repair'))
                    except (PipelineError,ValueError,KeyError,TypeError,OSError) as exc:
                        result={'correct':False,'schema_valid':False,'requests':None,'usage':{},'error':type(exc).__name__}
                    rows.append({'id':case.id,'category':case.category,'condition':condition,'seconds':round(time.perf_counter()-started,4),**result})
        finally:engine.close()
    summary={}
    for condition in ('direct','pipeline_no_repair','pipeline_repair'):
        subset=[r for r in rows if r['condition']==condition]
        summary[condition]={'cases':len(subset),'correct':sum(r['correct'] for r in subset),'schema_valid':sum(r['schema_valid'] for r in subset),'median_seconds':median(r['seconds'] for r in subset),'known_requests':sum(r['requests'] or 0 for r in subset),'request_count_unknown':sum(r['requests'] is None for r in subset),'usage_reporting_cases':sum(bool(r['usage']) for r in subset)}
    return {'name':name,'model':model.model,'expected_digest':model.expected_digest or None,'protocol':model.protocol,'temperature':model.temperature,'top_p':model.top_p,'context_tokens':model.context_tokens,'summary':summary,'cases':rows}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--workspace',type=Path,required=True);p.add_argument('--models',nargs='+',required=True);p.add_argument('--limit',type=int,default=18);args=p.parse_args()
    if not 1<=args.limit<=288 or len(args.models)!=len(set(args.models)):p.error('Use 1..288 cases and distinct configured models')
    if not runtime_report()['meets_reviewed_floors']:p.error('Real model evaluation requires a reviewed native runtime')
    configured=model_config(args.workspace.resolve());selected=[c for c in cases() if not c.tools][:args.limit]
    for name in args.models:
        if name not in configured or Model.parse(configured[name]).external:p.error('Each model must be an existing local configured provider')
    report={'version':__version__,'python':platform.python_version(),'platform':platform.platform(),'task_count':len(selected),'fixture':'pipelinebench synthetic non-tool cases','conditions':['direct','pipeline_no_repair','pipeline_repair'],'models':[asyncio.run(evaluate(name,configured[name],selected)) for name in args.models],'limitations':'Synthetic tasks; no retrieval/tool ablations, no claimed model-size advantage. Provider sampling, warmup and quantisation can affect results.'}
    print(json.dumps(report,indent=2));return 0

if __name__=='__main__':raise SystemExit(main())
