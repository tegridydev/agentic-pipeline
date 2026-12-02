"""Offline preparation and audit commands for native intelligence workflows."""
import argparse
import json
from pathlib import Path
from ..contracts import PipelineError
from ..security import safe_path
from .catalog import SPECS, definition
from .campaigns import prepare, audit, audit_campaign, write_json
from .reporting import report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('list')
    for name in ('prepare','audit','report'):
        p=sub.add_parser(name); p.add_argument('kind',choices=SPECS); p.add_argument('source',type=Path)
        if name=='prepare':
            p.add_argument('--root',type=Path,default=Path.cwd());p.add_argument('--job',required=True);p.add_argument('--model',default='local-primary');p.add_argument('--reviewer-model');p.add_argument('--shard-size',type=int,default=250)
        else: p.add_argument('output',type=Path)
        if name=='report':p.add_argument('--save',help='New output/ file relative to current workspace')
    p=sub.add_parser('audit-campaign');p.add_argument('manifest');p.add_argument('--root',type=Path,default=Path.cwd())
    p=sub.add_parser('prepare-localisation');p.add_argument('source',type=Path);p.add_argument('destination');p.add_argument('--locale',required=True);p.add_argument('--context',default='');p.add_argument('--glossary',default='')
    p=sub.add_parser('prepare-repository');p.add_argument('folder');p.add_argument('destination');p.add_argument('--kind',choices=('repository-intelligence','technical-documentation-factory'),default='repository-intelligence')
    p=sub.add_parser('prepare-entities');p.add_argument('source',type=Path);p.add_argument('destination')
    p=sub.add_parser('apply-mapping');p.add_argument('source',type=Path);p.add_argument('mapping',type=Path);p.add_argument('destination');p.add_argument('--approve',action='store_true')
    p=sub.add_parser('prepare-documents');p.add_argument('folder');p.add_argument('destination');p.add_argument('--kind',choices=('digital-archive-intelligence','knowledge-graph-construction'),default='digital-archive-intelligence')
    p=sub.add_parser('assemble-localisation');p.add_argument('source',type=Path);p.add_argument('output',type=Path);p.add_argument('destination');p.add_argument('--approve',action='store_true')
    args=parser.parse_args(argv)
    try:
        if args.command=='list': result=[{'id':s.name,'title':s.title,'input_fields':list(s.input_schema['properties'])} for s in SPECS.values()]
        elif args.command=='prepare': result=prepare(args.kind,args.source,args.root,args.job,args.model,args.shard_size,reviewer_model=args.reviewer_model)
        elif args.command=='audit': result=audit(args.kind,args.source,args.output)
        elif args.command=='audit-campaign': result=audit_campaign(args.root,args.manifest)
        elif args.command.startswith('prepare-') or args.command=='apply-mapping':
            from .adapters import write_rows, localisation_records, source_records, entity_candidates, document_records
            if args.command=='prepare-localisation': records=localisation_records(args.source,args.locale,args.context,args.glossary)
            elif args.command=='prepare-repository': records=source_records(Path.cwd(),args.folder,args.kind)
            elif args.command=='prepare-entities': records=entity_candidates(args.source)
            elif args.command=='prepare-documents': records=document_records(Path.cwd(),args.folder,args.kind)
            else:
                from .mapping import compile_mapping, transform
                from .campaigns import rows
                from ..contracts import parse_json
                from ..security import open_input
                from .contracts import require
                require(args.approve,'Explicit mapping approval required')
                path=args.mapping.absolute()
                with open_input(path.parent,safe_path(path.parent,path.name)) as stream: raw=stream.read(1024**2+1)
                require(len(raw)<=1024**2,'Mapping file too large')
                compiled=compile_mapping(parse_json(raw.decode('utf-8')));records=(transform(row,compiled) for row in rows(args.source))
            result=write_rows(Path.cwd(),args.destination,records)
        elif args.command=='assemble-localisation':
            from .contracts import require
            from .reporting import localisation_bundle
            require(args.approve,'Explicit human approval required')
            resource=localisation_bundle(args.source,args.output)
            path=safe_path(Path.cwd(),args.destination,write=True);path.parent.mkdir(parents=True,exist_ok=True);write_json(path,resource)
            result={'saved':args.destination,'segments':len(resource)}
        else:
            result=report(args.kind,args.source,args.output)
            if args.save:
                path=safe_path(Path.cwd(),args.save,write=True);path.parent.mkdir(parents=True,exist_ok=True);write_json(path,result)
                result={'saved':args.save,'cases':result['cases'],'human_review':'required'}
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0
    except (PipelineError,ValueError,OSError,KeyError,TypeError) as exc:
        # Do not echo raw evidence, filesystem paths or model responses on failure.
        parser.exit(2,f'Intelligence operation rejected ({type(exc).__name__}); check input, IDs, paths and limits.\n')
