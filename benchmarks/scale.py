"""Measured, isolated, synthetic end-to-end scaling benchmarks (no model or network).

Run the development interpreter directly; this does not certify the native runtime.
Every sample uses a fresh process and temporary workspace. No existing user data.
"""
from __future__ import annotations
import argparse
import asyncio
import cProfile
import csv
import hashlib
import json
import os
from pathlib import Path
import platform
import pstats
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from agentic_pipeline import Engine, Pipeline, __version__

MIB = 1024 ** 2
SCENARIOS = ('narrow', 'wide', 'batch', 'dag', 'cache', 'limit')


def memory():
    try:
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return rss / (MIB if sys.platform == 'darwin' else 1024)
    except ImportError:
        return None


def size_of(path):
    return sum(p.stat().st_size for p in path.rglob('*') if p.is_file())


def node(name, kind, parent=None, config=None, **extra):
    return {'id': name, 'kind': kind, 'depends_on': [parent] if parent else [],
            'config': config or {}, 'timeout': 600, **extra}


def fixture(root, scenario, count):
    # Independently construct exact expected JSONL bytes using stdlib JSON.
    h = hashlib.sha256()
    def expected(row):
        h.update((json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(',', ':'))+'\n').encode())
    payload = 'x' * (256 if scenario == 'wide' else 7)
    if scenario == 'dag':
        count = 1
    with (root/'data.csv').open('w', encoding='utf-8', newline='') as stream:
        w = csv.writer(stream)
        w.writerow(['id', 'name'])
        for i in range(count):
            w.writerow([i//2, ' '+payload+' '])
            if i % 2 == 0:
                expected({'id': str(i//2), 'name': payload})
    return count, h.hexdigest()


def pipeline(scenario, count, dag_nodes, output='output/data.jsonl', batch_size=1000):
    nodes = [node('load', 'input', config={'path': 'data.csv'}),
             node('clean', 'normalise', 'load', **({'batch_size': batch_size} if scenario == 'batch' else {})),
             node('unique', 'deduplicate', 'clean')]
    if scenario == 'dag':
        for i in range(dag_nodes-4):
            nodes.append(node(f'identity_{i:03}', 'identity', nodes[-1]['id']))
    nodes.append(node('write', 'output', nodes[-1]['id'], {'path':output}))
    limits = {'timeout': 900, 'concurrency': 4}
    if scenario != 'limit':
        # Explicit experimental budgets for workloads above the default caps.
        limits.update(max_records=max(1_000_000, count), max_bytes=512*MIB if scenario == 'wide' or count > 1_000_000 else 128*MIB)
    return Pipeline.parse({'id':'scale-bench', 'local_only':True, 'cache':scenario=='cache', 'limits':limits, 'nodes':nodes})


def file_digest(path):
    h = hashlib.sha256(); lines = 0
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(MIB), b''):
            h.update(chunk); lines += chunk.count(b'\n')
    return h.hexdigest(), lines


async def sample(scenario, count, dag_nodes, profile=False, batch_size=1000):
    with tempfile.TemporaryDirectory(prefix='agentic-scale-') as folder:
        root=Path(folder)
        count, expected=fixture(root, scenario, count)
        p=pipeline(scenario,count,dag_nodes,batch_size=batch_size)
        e=Engine(root)
        results=[]
        try:
            for iteration in range(2 if scenario=='cache' else 1):
                relative_output = 'output/data-warm.jsonl' if iteration else 'output/data.jsonl'
                if iteration: p=pipeline(scenario,count,dag_nodes,relative_output,batch_size=batch_size)
                profiler=cProfile.Profile() if profile else None
                cpu=time.process_time(); start=time.perf_counter()
                if profiler: profiler.enable()
                try: r=await e.run(p)
                finally:
                    if profiler: profiler.disable()
                elapsed=time.perf_counter()-start; cpu=time.process_time()-cpu
                events=e.store.events(r['id']); starts={}; stages={}
                for event in events:
                    name=event['node']; kind=event['event']
                    if kind=='node.running': starts[name]=event['at']
                    elif kind in ('node.completed','node.failed') and name in starts:
                        stages[name]=event['at']-starts[name]
                errors={n['id']:n['error'] for n in r['nodes'] if n['error']}
                expected_rejection=scenario=='limit' and r['status']=='failed' and errors.get('load')=='BudgetError'
                verified=False; output=root/relative_output
                if r['status']=='completed':
                    digest, lines=file_digest(output)
                    verified=digest==expected and lines==(count+1)//2
                status='passed' if (verified and scenario!='limit') or (expected_rejection and not output.exists()) else 'failed'
                row={'status':status,'run_status':r['status'],'records':count,'seconds':elapsed,'cpu_seconds':cpu,
                     'records_per_second':count/elapsed if verified else None,'output_verified':verified,
                     'expected_budget_rejection':expected_rejection,'errors':errors,'stage_seconds':stages,
                     'input_bytes':(root/'data.csv').stat().st_size,'output_bytes':output.stat().st_size if output.exists() else 0,
                     'workspace_bytes':size_of(root),'state_bytes':size_of(root/'.pipeline'),
                     'blob_bytes':size_of(root/'.pipeline/blobs'),'peak_rss_mib':memory(),
                     'checkpoint_commits':sum(ev['event']=='node.batch_committed' for ev in events),
                     'cache_hits':sum(ev['event']=='node.cache_hit' for ev in events),'limits':p.snapshot()['limits']}
                if profiler:
                    stats=pstats.Stats(profiler)
                    ordered=sorted(stats.stats.items(), key=lambda item:item[1][2],reverse=True)[:20]
                    row['profile']=[{'function':f'{Path(k[0]).name}:{k[1]}:{k[2]}','calls':v[1],'self_seconds':v[2],'cumulative_seconds':v[3]} for k,v in ordered]
                results.append(row)
            return results
        finally: e.close()


def environment():
    info={'version':__version__,'python':platform.python_version(),'sqlite':sqlite3.sqlite_version,'platform':platform.platform(),'cpu_count':os.cpu_count()}
    for name,path in [('cpu_quota','/sys/fs/cgroup/cpu.max'),('memory_limit_bytes','/sys/fs/cgroup/memory.max')]:
        try: info[name]=Path(path).read_text().strip()
        except OSError: pass
    try: info['cpu_model']=next(line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name'))
    except (OSError,StopIteration): pass
    return info


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--scenario',choices=SCENARIOS,default='narrow'); ap.add_argument('--sizes',type=int,nargs='+',default=[100000,1000000]); ap.add_argument('--repeats',type=int,default=3)
    ap.add_argument('--batch-size',type=int,default=1000,help='Records per checkpoint for batch scenario (1–10000)'); ap.add_argument('--dag-nodes',type=int,default=256); ap.add_argument('--profile',action='store_true'); ap.add_argument('--child',action='store_true',help=argparse.SUPPRESS)
    a=ap.parse_args()
    if not all(1<=n<=5_000_000 for n in a.sizes) or not 1<=a.repeats<=10 or not 4<=a.dag_nodes<=256: ap.error('Out of range')
    if not 1<=a.batch_size<=10000: ap.error('Batch size must be 1–10000')
    if a.scenario!='batch' and a.batch_size!=1000: ap.error('Batch size is only used for batch scenario')
    if a.scenario=='wide' and max(a.sizes)>1_000_000: ap.error('Wide workload capped at one million records')
    if a.scenario=='limit' and a.sizes!=[1_000_001]: ap.error('Limit scenario requires --sizes 1000001')
    if a.child:
        if len(a.sizes)!=1: ap.error('Child requires exactly one size')
        print(json.dumps(asyncio.run(sample(a.scenario,a.sizes[0],a.dag_nodes,a.profile,a.batch_size)))); return 0
    groups=[]
    for n in a.sizes:
        runs=[]
        for _ in range(a.repeats):
            cmd=[sys.executable,__file__,'--child','--scenario',a.scenario,'--sizes',str(n),'--dag-nodes',str(a.dag_nodes),'--batch-size',str(a.batch_size)]
            if a.profile: cmd.append('--profile')
            try:
                r=subprocess.run(cmd,capture_output=True,text=True,timeout=1000,check=True)
                runs.append(json.loads(r.stdout))
            except (subprocess.SubprocessError,ValueError) as exc:
                runs.append([{'status':'failed','error':type(exc).__name__}])
        summary=[]
        for idx in range(2 if a.scenario=='cache' else 1):
            rows=[r[idx] for r in runs if len(r)>idx and r[idx]['status']=='passed']
            out={'iteration':idx+1,'passed':len(rows),'attempted':a.repeats}
            if rows:
                for key in ('seconds','cpu_seconds','records_per_second','peak_rss_mib','workspace_bytes','state_bytes','blob_bytes'):
                    values=[r[key] for r in rows if r[key] is not None]
                    if values: out['median_'+key]=statistics.median(values)
                keys=sorted(set().union(*(r['stage_seconds'].keys() for r in rows)))
                out['median_stage_seconds']={k:statistics.median([r['stage_seconds'][k] for r in rows if k in r['stage_seconds']]) for k in keys}
            summary.append(out)
        groups.append({'requested_records':n,'summary':summary,'samples':runs})
    result={'environment':environment(),'scenario':a.scenario,'dag_nodes':a.dag_nodes if a.scenario=='dag' else None,'profile_enabled':a.profile,'batch_size':a.batch_size if a.scenario=='batch' else None,'groups':groups}
    print(json.dumps(result,indent=2)); return int(any(s['passed']!=s['attempted'] for g in groups for s in g['summary']))

if __name__=='__main__': raise SystemExit(main())
