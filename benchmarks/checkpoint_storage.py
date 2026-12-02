"""Synthetic checkpoint storage and offline retirement benchmark.

Uses a disposable workspace and explicitly ages synthetic journal/file timestamps;
never invokes maintenance on an existing workspace or relaxes the production age floor.
"""
from __future__ import annotations
import argparse
import asyncio
import json
import os
from pathlib import Path
import tempfile
import time
from scale import Engine, fixture, pipeline, file_digest, environment
from agentic_pipeline.storage_maintenance import storage_report, retire_checkpoints, reclaim


async def run(records):
    with tempfile.TemporaryDirectory(prefix='checkpoint-storage-') as directory:
        root=Path(directory)
        count, expected=fixture(root,'batch',records)
        engine=Engine(root)
        try:
            started=time.perf_counter()
            result=await engine.run(pipeline('batch',count,256))
            execution_seconds=time.perf_counter()-started
            if result['status']!='completed': raise RuntimeError('Synthetic workflow failed')
            output=root/'output/data.jsonl'
            if file_digest(output)!=(expected,(count+1)//2): raise RuntimeError('Unexpected output')
            store=engine.store; rid=result['id']
            # Only synthetic files and timestamps in this disposable workspace.
            with store.db:store.db.execute('UPDATE runs SET ended=? WHERE id=?',(time.time()-100000,rid))
            for path in store.blobs.iterdir():os.utime(path,(time.time()-100000,)*2)
            before=storage_report(store)['blob_bytes']
            preview=retire_checkpoints(store)
            started=time.perf_counter()
            applied=retire_checkpoints(store,apply=True,offline_confirm=True)
            retirement_seconds=time.perf_counter()-started
            started=time.perf_counter(); removed=0
            while True:
                report=reclaim(store,limit=1000,apply=True,offline_confirm=True)
                removed+=report['removed_bytes']
                if not report['removed_count']:break
            reclaim_seconds=time.perf_counter()-started
            after=storage_report(store)['blob_bytes']
            from agentic_pipeline.storage import Artifact
            for n in result['nodes']:
                if n['artifact']:store.verify(Artifact(**json.loads(n['artifact'])))
            if file_digest(output)!=(expected,(count+1)//2) or before-after!=removed or removed!=preview['potential_orphan_bytes']:
                raise RuntimeError('Reclamation changed output or accounting did not reconcile')
            return {'status':'passed','records':count,'execution_seconds':execution_seconds,
                    'before_blob_bytes':before,'after_blob_bytes':after,'removed_bytes':removed,
                    'retirement_seconds':retirement_seconds,'reclaim_seconds':reclaim_seconds,
                    'retired_checkpoints':sum(n['checkpoints'] for n in applied['nodes']),
                    'output_verified':True,'synthetic_age_simulated':True,'environment':environment()}
        finally:engine.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--records',type=int,default=100000);args=parser.parse_args()
    if not 1<=args.records<=1_000_000:parser.error('records must be 1..1000000')
    print(json.dumps(asyncio.run(run(args.records)),indent=2))
