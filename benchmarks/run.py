"""Repeatable offline end-to-end benchmark, one fresh process per dataset size."""
import argparse,asyncio,csv,json,platform,sys,tempfile,time,tracemalloc,sqlite3,subprocess
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from agentic_pipeline import Pipeline,Engine

async def sample(count, tracing):
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder)
        with (root/'data.csv').open('w',newline='') as f:
            w=csv.writer(f); w.writerow(['id','name']); w.writerows((i//2,' Example ') for i in range(count))
        p=Pipeline.parse({'id':'bench','nodes':[{'id':'load','kind':'input','config':{'path':'data.csv'}},{'id':'normalise','kind':'normalise','depends_on':['load']},{'id':'unique','kind':'deduplicate','depends_on':['normalise']},{'id':'write','kind':'output','depends_on':['unique'],'config':{'path':'output/data.jsonl'}}]})
        e=Engine(root)
        if tracing: tracemalloc.start()
        t=time.perf_counter(); r=await e.run(p); elapsed=time.perf_counter()-t; _,peak=tracemalloc.get_traced_memory()
        if tracing: tracemalloc.stop()
        e.close()
        if r['status']!='completed': raise RuntimeError('Benchmark failed: '+r['status'])
        with (root/'output/data.jsonl').open() as f: output_count=sum(1 for _ in f)
        if output_count!=(count+1)//2: raise RuntimeError('Unexpected output count')
        rss=None
        try:
            import resource
            value=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            rss=round(value/(1024**2 if sys.platform=='darwin' else 1024),3)
        except ImportError: pass
        return {'input_records':count,'output_records':output_count,'seconds':round(elapsed,3),'python_peak_mib':round(peak/1024**2,3) if tracing else None,'process_peak_rss_mib':rss,'tracemalloc_enabled':tracing}

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--records',type=int); parser.add_argument('--trace',action='store_true'); args=parser.parse_args()
    if args.records is not None:
        if not 1<=args.records<=1_000_000: parser.error('records must be 1..1000000')
        print(json.dumps(asyncio.run(sample(args.records,args.trace)))); return
    results=[]
    for count in (1000,10000,100000,1000000):
        command=[sys.executable,str(Path(__file__).resolve()),'--records',str(count)]
        if count<=100000: command.append('--trace')
        results.append(json.loads(subprocess.check_output(command,timeout=650,text=True)))
    print(json.dumps({'environment':{'python':platform.python_version(),'platform':platform.platform(),'sqlite':sqlite3.sqlite_version},'results':results},indent=2))
if __name__=='__main__': main()
