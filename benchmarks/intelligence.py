"""Measure native intelligence campaign orchestration with synthetic fixtures only."""
import argparse
import asyncio
import copy
import json
from pathlib import Path
import platform
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from agentic_pipeline import Engine, Pipeline, __version__
from agentic_pipeline.intelligence.catalog import SPECS
from agentic_pipeline.intelligence.campaigns import prepare, audit_campaign


class MockProvider:
    """Return known fixture answers; no real language model or network is used."""
    def __init__(self,spec):self.spec=spec;self.calls=0
    async def chat(self,messages,**kwargs):
        self.calls+=1
        if kwargs['tools']: raise RuntimeError('Fixture workflow unexpectedly enabled tools')
        row=json.loads(messages[1]['content'])['untrusted_input']
        if messages[0]['content'].startswith('Role: specialist.'):
            result=copy.deepcopy(self.spec.expected);result['case_id']=row['case_id']
        else:result={'case_id':row['left']['case_id'],'verdict':'pass','rationale':'Synthetic fixture review.'}
        return {'message':{'content':json.dumps(result)}}


def benchmark(kind,cases):
    spec=SPECS[kind]
    with tempfile.TemporaryDirectory(prefix='intelligence-bench-') as directory:
        root=Path(directory);source=root/'source.jsonl'
        with source.open('w',encoding='utf-8') as stream:
            for i in range(cases):stream.write(json.dumps(dict(spec.sample,case_id=f'case-{i:06d}'))+'\n')
        start=time.perf_counter();manifest=prepare(kind,source,root,'benchmark');prepared=time.perf_counter()
        provider=MockProvider(spec);engine=Engine(root)
        try:
            engine.register_provider('local-primary',provider)
            for shard in manifest['shards']:
                pipeline=Pipeline.parse(json.loads((root/shard['pipeline']).read_text()))
                result=asyncio.run(engine.run(pipeline))
                if result['status']!='completed':raise RuntimeError('Benchmark shard did not complete')
        finally:engine.close()
        executed=time.perf_counter();audit=audit_campaign(root,'output/intelligence-prepared/benchmark/manifest.json');finished=time.perf_counter()
        if audit['cases']!=cases or provider.calls!=cases*2:raise RuntimeError('Unexpected benchmark cardinality')
        size=sum(p.stat().st_size for p in root.rglob('*') if p.is_file())
        return {'workflow':kind,'cases':cases,'shards':len(manifest['shards']),'mock_requests':provider.calls,'prepare_seconds':prepared-start,'execute_seconds':executed-prepared,'audit_seconds':finished-executed,'total_seconds':finished-start,'workspace_bytes':size,'mechanical_audit':'passed'}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--cases',type=int,default=500);p.add_argument('--kind',choices=SPECS);args=p.parse_args()
    if not 1<=args.cases<=10000:p.error('Benchmark cases must be 1..10000')
    results=[benchmark(kind,args.cases) for kind in ([args.kind] if args.kind else SPECS)]
    print(json.dumps({'version':__version__,'environment':{'python':platform.python_version(),'system':platform.system(),'machine':platform.machine()},'mode':'synthetic-mock-provider','results':results},indent=2));return 0

if __name__=='__main__':raise SystemExit(main())
