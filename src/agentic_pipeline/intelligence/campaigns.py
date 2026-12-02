"""Bounded preparation, independent audits and immutable campaign manifests."""
from ..durability import publish_new
from collections import Counter
import hashlib
import json
from pathlib import Path
from ..validation_primitives import job_name
from tempfile import SpooledTemporaryFile
from ..contracts import canonical, parse_json, ident
from ..schemas import validate
from ..security import safe_path, open_input
from .catalog import SPECS, MAX_CASES, definition
from .contracts import REVIEW, require

MAX_INPUT_BYTES = 128 * 1024**2
MAX_LINE = 128 * 1024
MAX_CAMPAIGN_CASES = 100_000


def rows(path):
    """Read bounded regular JSONL input relative to a trusted parent directory."""
    path = Path(path).absolute()
    with open_input(path.parent, safe_path(path.parent, path.name)) as stream:
        while line := stream.readline(MAX_LINE + 1):
            require(len(line) <= MAX_LINE, 'JSONL line exceeds size limit')
            yield parse_json(line.decode('utf-8'))


def digest(path):
    path = Path(path).absolute()
    with open_input(path.parent, safe_path(path.parent, path.name)) as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, value):
    """Atomic no-clobber publication within a trusted workspace directory."""
    import os
    from tempfile import NamedTemporaryFile
    temp=None
    try:
        with NamedTemporaryFile(mode='w', encoding='utf-8', newline='\n', dir=path.parent, prefix='.intelligence-', delete=False) as stream:
            temp=Path(stream.name)
            json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False)
            stream.write('\n');stream.flush();os.fsync(stream.fileno())
        publish_new(temp,path)
    finally:
        if temp is not None:temp.unlink(missing_ok=True)


def prepare(kind, source, root, job, model='local-primary', shard_size=MAX_CASES, *, reviewer_model=None):
    spec = SPECS[kind]
    require(job_name(job), 'Invalid job name')
    require(type(shard_size) is int and 1 <= shard_size <= MAX_CASES, 'Invalid shard size')
    ident(model)
    reviewer_model=ident(reviewer_model if reviewer_model is not None else model)
    require('tiny-classifier' not in (model,reviewer_model),'Instruction-following model required')
    root = Path(root).resolve()
    target = safe_path(root, f'output/intelligence-prepared/{job}', write=True)
    result_dir = safe_path(root, f'output/intelligence/{job}', write=True)
    require(not result_dir.exists(), 'Campaign output already exists')
    seen = set(); size = 0
    with SpooledTemporaryFile(max_size=1024**2, mode='w+t', encoding='utf-8', newline='\n') as snapshot:
        for row in rows(source):
            validate(row,spec.input_schema)
            key = row['case_id']; require(key not in seen,'Duplicate case ID'); seen.add(key)
            line = canonical(row)+'\n'; size += len(line.encode('utf-8'))
            require(len(seen)<=MAX_CAMPAIGN_CASES and size<=MAX_INPUT_BYTES,'Campaign input limit exceeded')
            snapshot.write(line)
        require(seen,'Empty campaign')
        target.mkdir(parents=True, exist_ok=False)
        shards = []; batch = []
        def flush():
            name = f'shard-{len(shards)+1:04d}'
            relative = (target.relative_to(root)/f'{name}.jsonl').as_posix()
            graph = (target.relative_to(root)/f'{name}.json').as_posix()
            output = f'output/intelligence/{job}/{name}.jsonl'
            with (root/relative).open('x', encoding='utf-8', newline='\n') as stream: stream.writelines(batch)
            write_json(root/graph, definition(kind,relative,output,model,reviewer_model=reviewer_model))
            shards.append({'input':relative,'pipeline':graph,'output':output,'cases':len(batch),'input_sha256':digest(root/relative),'pipeline_sha256':digest(root/graph)})
            batch.clear()
        snapshot.seek(0)
        for line in snapshot:
            batch.append(line)
            if len(batch)==shard_size: flush()
        if batch: flush()
        manifest={'schema_version':1,'kind':kind,'job':job,'model':model,'reviewer_model':reviewer_model,'review_mode':'same_model' if reviewer_model==model else 'separate_connection','cases':len(seen),'shards':shards,'note':'Prepared only. Execute and audit each shard separately.'}
        write_json(target/'manifest.json',manifest)
    return manifest


def audit_rows(kind, source, output):
    """Return checked records. A pass is not semantic verification or user approval."""
    spec = SPECS[kind]
    original = {}
    for row in rows(source):
        validate(row,spec.input_schema)
        require(row['case_id'] not in original and len(original)<MAX_CASES,'Duplicate or oversized source shard')
        original[row['case_id']] = row
    require(original,'Empty source shard')
    seen = set(); result=[]
    for item in rows(output):
        require(isinstance(item,dict) and set(item)=={'left','right'},'Invalid joined report')
        packet, review = item['left'],item['right']
        require(isinstance(packet,dict) and isinstance(review,dict),'Missing candidate or review')
        validate(review,REVIEW)
        key = packet.get('left.case_id')
        require(isinstance(key,str) and key in original and key not in seen,'Unknown or duplicate case ID')
        seen.add(key); raw=original[key]
        require(review['case_id']==key,'Review ID mismatch')
        for field,value in raw.items(): require(packet.get('left.'+field)==value,'Source snapshot mismatch')
        # Domain output schemas are flat except for arrays, which flatten preserves.
        expected_fields = spec.output_schema['properties']
        candidate={field:packet.get('right.'+field) for field in expected_fields}
        validate(candidate,spec.output_schema)
        require(set(packet)=={'left.'+field for field in raw}|{'right.'+field for field in expected_fields},'Unexpected joined fields')
        spec.validate_evidence(raw,candidate)
        result.append({'source':raw,'candidate':candidate,'review':review,'source_sha256':hashlib.sha256(canonical(raw).encode()).hexdigest()})
    require(seen==set(original),'Missing report cases')
    return result


def audit(kind,source,output):
    checked=audit_rows(kind,source,output)
    return {'workflow':kind,'cases':len(checked),'verdicts':dict(Counter(r['review']['verdict'] for r in checked)),
            'mechanical_audit':'passed','semantic_validation':'not_performed','human_review':'required'}


def audit_campaign(root, manifest_path):
    """Audit exact prepared inputs and definitions, with globally unique case IDs."""
    root=Path(root).resolve()
    path=safe_path(root,manifest_path)
    with open_input(root,path) as stream: raw=stream.read(4*1024**2+1)
    require(len(raw)<=4*1024**2,'Manifest exceeds size limit')
    manifest=parse_json(raw.decode('utf-8'))
    require(manifest['schema_version']==1 and manifest['kind'] in SPECS,'Unknown campaign contract')
    job=manifest['job']; require(job_name(job),'Invalid job')
    require(1<=len(manifest['shards'])<=MAX_CAMPAIGN_CASES,'Invalid shard count')
    counts=Counter(); ids=set(); reports=[]
    for index,shard in enumerate(manifest['shards'],1):
        name=f'shard-{index:04d}'
        prefix=f'output/intelligence-prepared/{job}/{name}'
        require(shard['input']==prefix+'.jsonl' and shard['pipeline']==prefix+'.json' and shard['output']==f'output/intelligence/{job}/{name}.jsonl','Unexpected manifest path')
        source,graph,output=(safe_path(root,shard[k]) for k in ('input','pipeline','output'))
        require(digest(source)==shard['input_sha256'] and digest(graph)==shard['pipeline_sha256'],'Prepared input or graph changed')
        checked=audit_rows(manifest['kind'],source,output)
        require(len(checked)==shard['cases'],'Manifest count mismatch')
        for row in checked:
            key=row['source']['case_id']; require(key not in ids,'Duplicate campaign case ID'); ids.add(key); counts[row['review']['verdict']]+=1
            require(len(ids)<=MAX_CAMPAIGN_CASES,'Campaign limit exceeded')
        reports.append({'shard':name,'cases':len(checked),'output_sha256':digest(output)})
    require(len(ids)==manifest['cases'],'Campaign count mismatch')
    return {'workflow':manifest['kind'],'cases':len(ids),'verdicts':dict(counts),'shards':reports,'mechanical_audit':'passed','human_review':'required'}
