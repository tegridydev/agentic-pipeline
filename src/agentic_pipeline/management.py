"""Read-only run analysis and explicitly scoped maintenance operations."""
from __future__ import annotations
from .durability import publish_new
import time
from .contracts import PipelineError, parse_json, integer


def manifest(store, rid: str) -> dict:
    run=store.run(rid)
    nodes=list(store.node_rows(rid).values())
    events=store.events(rid)
    counters=store.counters(rid)
    usage={}
    for event in events:
        if event['event']=='agent.usage':
            for k,v in parse_json(event['detail']).items(): usage[k]=usage.get(k,0)+v
    for node in nodes:
        if node['artifact']: node['artifact']=parse_json(node['artifact'])
        node['sources']=parse_json(node['sources'])
    elapsed=(run['ended'] or time.time())-run['started']
    return {'run':{**run,'snapshot':parse_json(run['snapshot'])},'fingerprint':store.meta(rid,'fingerprint'), 'nodes':nodes,'metrics':{'elapsed_seconds':max(0,elapsed),'counters':counters,'reported_token_usage':usage,'event_count':len(events),'quarantined':store.dead_count(rid)},'events':events}


def lineage(store,digest:str) -> list[dict]:
    store.path(digest) # validate syntax even when missing
    return [{'run':r['run'],'node':r['id'],'artifact':parse_json(r['artifact']),'sources':parse_json(r['sources'])} for r in store.artifact_references() if parse_json(r['artifact'])['digest']==digest or digest in parse_json(r['sources'])]


def preview(store,digest:str,limit:int=20) -> list:
    from itertools import islice
    integer(limit,'preview limit',1,100)
    a=store.descriptor(digest,verify=False,completed_only=False)
    return list(islice(store.records(a),limit))


def orphan_candidates(store) -> dict:
    # Read-only: another process can publish a blob before referencing it.
    referenced=store.referenced_digests()
    candidates=[]
    for path in store.blobs.iterdir():
        if len(path.name)==64 and all(x in '0123456789abcdef' for x in path.name) and path.name not in referenced and not path.is_symlink() and path.is_file(): candidates.append({'digest':path.name,'bytes':path.stat().st_size})
    return {'advisory_only':True,'candidates':candidates,'bytes':sum(x['bytes'] for x in candidates)}


def export_dead_letters(store,rid,relative,node=None):
    import os,tempfile
    from pathlib import Path
    from .security import safe_path
    from .contracts import canonical
    store.run(rid); target=safe_path(store.root,relative,write=True)
    if target.suffix.lower()!='.jsonl': raise PipelineError('Dead-letter export requires JSONL')
    target.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(dir=target.parent,prefix='.dead-letters-'); count=0
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            for row in store.dead_letters(rid,node):
                f.write(canonical(parse_json(row['record']))+'\n'); count+=1
            f.flush(); os.fsync(f.fileno())
        publish_new(name,target)
    finally: Path(name).unlink(missing_ok=True)
    return {'path':relative,'records':count,'note':'Original rejected records; review and use as input in a new run.'}
