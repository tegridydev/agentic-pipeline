"""Prepare bounded real-data shards and audit candidate exports; no inference here."""
from __future__ import annotations
import argparse
from collections import Counter
import json
from pathlib import Path
from agentic_pipeline.contracts import parse_json, canonical
from agentic_pipeline.schemas import validate
from .advanced import KINDS, MAX_CASES, SOURCES, SCHEMAS, definition


def rows(path):
    with Path(path).open('rb') as f:
        while line:=f.readline(65537):
            if len(line)>65536: raise ValueError('JSONL record exceeds 64 KiB')
            yield parse_json(line.decode('utf-8'))


def source_index(kind,path):
    result={}
    for row in rows(path):
        validate(row,SOURCES[kind]); key=row['case_id']
        if key in result: raise ValueError('Duplicate source case ID')
        if len(result)>=MAX_CASES: raise ValueError('Use a shard with at most 1000 records')
        result[key]=row
    if not result: raise ValueError('Empty source shard')
    return result


def require(condition,message):
    if not condition: raise ValueError(message)


def quote_check(quote,source,label,allow_empty):
    require((not quote and allow_empty) or (len(quote.strip())>=12 and quote in source),f'{label}: invalid evidence excerpt')


def audit(kind,source,output):
    """Audit association, cardinality, schema, exact excerpts and conservative decisions.

    A successful audit does NOT establish semantic truth or human approval.
    """
    original=source_index(kind,source); seen=set(); counts=Counter()
    for record in rows(output):
        require(isinstance(record,dict) and set(record)=={'left','right'},'Invalid report structure')
        packet,review=record['left'],record['right']
        require(isinstance(packet,dict) and isinstance(review,dict),'Missing joined candidate or review')
        key=packet.get('left.case_id'); require(isinstance(key,str) and key in original and key not in seen,'Unknown or duplicate report case ID')
        seen.add(key); raw=original[key]; require(review.get('case_id')==key,'Reviewer ID mismatch')
        if kind==KINDS[2]:
            for field,value in raw.items(): require(packet.get('left.'+field)==value,'Source mismatch')
            candidate={field:packet.get('right.'+field) for field in SCHEMAS['generate-qa']['properties']}
            validate(candidate,SCHEMAS['generate-qa']); validate(review,SCHEMAS['challenge-qa'])
            require(candidate['case_id']==key,'Generator ID mismatch')
            quote_check(candidate['quote'],raw['passage'],'QA',False)
            require(candidate['answer'] in candidate['quote'],'Answer not present in cited quote')
        else:
            first,second,judge,src_a,src_b,field = (('extract-a','extract-b','compare','source_a','source_b','stance') if kind==KINDS[0] else ('implementation-review','test-review','prioritise','implementation','tests','coverage'))
            for name,value in raw.items():
                prefix='left.' if name=='case_id' else 'left.left.'
                require(packet.get(prefix+name)==value,'Source mismatch')
            a={name:packet.get('left.right.'+name) for name in SCHEMAS[first]['properties']}
            b={name:packet.get('right.'+name) for name in SCHEMAS[second]['properties']}
            validate(a,SCHEMAS[first]); validate(b,SCHEMAS[second]); validate(review,SCHEMAS[judge])
            require(a['case_id']==b['case_id']==key,'Analyst ID mismatch')
            for label,assessment,src in [('A',a,src_a),('B',b,src_b)]:
                quote_check(assessment['quote'],raw[src],label,assessment[field] in ('unclear','missing'))
            values={a[field],b[field]}
            if kind==KINDS[0]:
                expected='insufficient' if 'unclear' in values else ('agreement' if len(values)==1 else 'conflict')
                # A reconciler can flag scope ambiguity instead of overclaiming.
                require(review['verdict'] in (expected,'insufficient'),'Verdict contradicts the recorded stances')
            else:
                expected='gap' if values & {'missing','partial'} else ('uncertain' if 'unclear' in values else 'covered')
                require(review['verdict']==expected,'Verdict contradicts the coverage assessments')
        counts[review['verdict']]+=1
    require(seen==set(original),'Missing report cases')
    return {'workflow':kind,'cases':len(seen),'verdicts':dict(sorted(counts.items())),'mechanical_audit':'passed','semantic_validation':'not_performed','human_review':'required'}


def prepare(kind,source,root,job,model):
    """Validate full source before writing; materialise non-overwriting shard inputs and definitions."""
    from ..validation_primitives import job_name
    from tempfile import SpooledTemporaryFile
    from agentic_pipeline.contracts import ident
    from agentic_pipeline.security import safe_path
    from agentic_pipeline import Pipeline
    if not job_name(job): raise ValueError('Invalid job name')
    ident(model)
    require(model!='tiny-classifier','An instruction-following model is required')
    root=Path(root).resolve()
    target=safe_path(root,f'output/advanced-prepared/{job}',write=True)
    # Snapshot once so a changing source cannot bypass ID or schema validation.
    seen=set(); count=0; size=0
    with SpooledTemporaryFile(max_size=1024**2,mode='w+t',encoding='utf-8') as snapshot:
        for row in rows(source):
            validate(row,SOURCES[kind]); key=row['case_id']; require(key not in seen,'Duplicate source case ID'); seen.add(key); count+=1
            encoded=canonical(row)+'\n'; size+=len(encoded.encode('utf-8'))
            require(count<=100000 and size<=128*1024**2,'Preparation limit: 100,000 cases / 128 MiB')
            snapshot.write(encoded)
        require(count>0,'Empty input')
        target.mkdir(parents=True,exist_ok=False)
        paths=[]; batch=[]
        def flush():
            name=f'shard-{len(paths)+1:04d}'; relative=target.relative_to(root)/f'{name}.jsonl'
            dest=f'output/advanced/{job}/{name}.jsonl'
            pipeline=definition(kind,relative.as_posix(),dest,model)
            Pipeline.parse(pipeline)
            with (root/relative).open('x',encoding='utf-8') as f: f.writelines(batch)
            with (target/f'{name}.json').open('x',encoding='utf-8') as f: json.dump(pipeline,f,indent=2)
            paths.append({'pipeline':(target.relative_to(root)/f'{name}.json').as_posix(),'input':relative.as_posix(),'output':dest,'cases':len(batch)})
            batch.clear()
        snapshot.seek(0)
        for line in snapshot:
            batch.append(line)
            if len(batch)==MAX_CASES: flush()
        if batch: flush()
        manifest={'job':job,'workflow':kind,'cases':count,'shards':paths,'note':'Run and audit each shard independently; no model requests made.'}
        with (target/'manifest.json').open('x',encoding='utf-8') as f: json.dump(manifest,f,indent=2)
    return manifest


def main():
    p=argparse.ArgumentParser(description=__doc__); sub=p.add_subparsers(dest='command',required=True)
    a=sub.add_parser('audit'); a.add_argument('kind',choices=KINDS); a.add_argument('source',type=Path); a.add_argument('output',type=Path)
    b=sub.add_parser('prepare'); b.add_argument('kind',choices=KINDS); b.add_argument('source',type=Path); b.add_argument('--root',type=Path,default=Path.cwd()); b.add_argument('--job',required=True); b.add_argument('--model',default='local-primary')
    args=p.parse_args()
    try: result=audit(args.kind,args.source,args.output) if args.command=='audit' else prepare(args.kind,args.source,args.root,args.job,args.model)
    except (ValueError,OSError,TypeError,KeyError) as exc: p.exit(2,f'Advanced workflow rejected: {exc}\n')
    except Exception as exc: p.exit(2,f'Advanced workflow rejected: {type(exc).__name__}\n')
    print(json.dumps(result,indent=2)); return 0

if __name__=='__main__': raise SystemExit(main())
