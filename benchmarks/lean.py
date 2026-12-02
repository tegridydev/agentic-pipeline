"""Repeatable targeted benchmark of the current engine.
Only synthetic data. No network, model weights or runtime security override.
"""
import json, platform, random, sqlite3, sys, tempfile, time, subprocess
from pathlib import Path
from statistics import median
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from agentic_pipeline import __version__
from agentic_pipeline.contracts import canonical
from agentic_pipeline.storage import Artifact, Store
from agentic_pipeline.retrieval import encode_vector, decode_vector

def timed(fn,n=9):
    result=[]
    for _ in range(n):
        start=time.perf_counter();fn();result.append(time.perf_counter()-start)
    return {'median_ms':median(result)*1000,'samples_ms':[x*1000 for x in result]}

def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);s=Store(root,journal_only=True);count=50000
        try:
            # Warm file-backed journal, real descriptor method (excluding blob verification).
            with s.db:
                s.db.executemany("INSERT INTO nodes(run,id,status,artifact) VALUES(?,?,'completed',?)",((str(i),'node',canonical(Artifact(f'{i:064x}',1,8).dict())) for i in range(count)))
            target=f'{count-1:064x}'
            assert s.descriptor(target,verify=False).digest==target
            lookup=timed(lambda:s.descriptor(target,verify=False))
        finally:s.close()
        def reopen():
            with_store=Store(root,journal_only=True);with_store.close()
        opens=timed(reopen,31)
    rng=random.Random(12345);vectors=[[rng.uniform(-1,1) for _ in range(1024)] for _ in range(256)];payloads=[encode_vector(v) for v in vectors]
    assert [decode_vector(p) for p in payloads]==vectors
    encoded=sum(len(p.encode()) if isinstance(p,str) else len(p) for p in payloads)
    decode=timed(lambda:[decode_vector(p) for p in payloads])
    encode=timed(lambda:[encode_vector(v) for v in vectors])
    checkout=Path(__file__).resolve().parents[1]
    def help_launch():subprocess.run([sys.executable,str(checkout/'agentic.py'),'--help'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
    startup=timed(help_launch)
    print(json.dumps({'version':__version__,'python':platform.python_version(),'sqlite':sqlite3.sqlite_version,'platform':platform.platform(),'descriptor_50k':lookup,'journal_open':opens,'vector_payload_bytes':encoded,'vector_decode_256x1024':decode,'vector_encode_256x1024':encode,'help_subprocess':startup},indent=2))
if __name__=='__main__':main()
