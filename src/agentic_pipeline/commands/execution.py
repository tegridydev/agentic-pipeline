"""Execution commands using an existing engine."""

from __future__ import annotations
import asyncio
import sys
from ..contracts import PipelineError
from ..application import definition
from .output import dump


def builder(root, args, e):
    from ..editing import edit_pipeline
    edit_pipeline(root, e)
    return 0

def workflow(root, args, e):
    cmd = args.cmd
    p = definition(root, args.path)
    if cmd == 'validate' or args.dry_run:
        order = e.validate(p)
        from ..processors import input_files
        dump({'valid': True, 'order': order, 'local_only': p.local_only, 'nodes': p.snapshot()['nodes'], 'input_files': {n.id: [str(f.relative_to(root)) for f in input_files(root, n.config, p.limits)] for n in p.nodes if n.kind == 'input'}})
        return 0
    e.on_event = None if args.quiet else lambda r, n, s: print(f'{n}: {s}', file=sys.stderr)
    result = asyncio.run(e.run(p, approved=args.approve))
    dump(result)
    return 0 if result['status'] == 'completed' else 3

def runs(root, args, e):
    if args.action == 'list':
        dump(e.store.run_rows(args.limit, offset=args.offset, status=args.status or None, pipeline=args.pipeline or None))
    elif args.action == 'events':
        e.store.run(args.id)
        dump(list(e.store.iter_events(args.id, after=args.after, limit=args.limit if args.limit is not None else 200)))
    elif args.action == 'interrupted':
        interrupted = []
        for r in e.runs():
            if r['status'] != 'running':
                continue
            try:
                with e.store.ownership(r['id']):
                    interrupted.append(r)
            except PipelineError:
                pass
        dump(interrupted)
    elif args.action == 'inspect':
        dump(e.inspect(args.id))
    elif args.action in ('pause', 'cancel'):
        dump({'requested': e.store.control(args.id, args.action)})
    elif args.action == 'manifest':
        from ..management import manifest
        dump(manifest(e.store, args.id))
    elif args.action == 'dead-letters':
        dump(e.store.dead_letters(args.id, args.node))
    elif args.action == 'export-dead-letters':
        from ..management import export_dead_letters
        dump(export_dead_letters(e.store, args.id, args.destination, args.node))
    else:
        result = asyncio.run(e.resume(args.id, approved=args.approve))
        dump(result)
        return 0 if result['status'] == 'completed' else 3
    return 0

def artifacts(root, args, e):
    from ..management import lineage, preview, orphan_candidates
    if args.action == 'list':
        dump(e.artifacts())
    elif args.action == 'lineage':
        dump(lineage(e.store, args.digest))
    elif args.action == 'preview':
        dump(preview(e.store, args.digest, args.limit))
    else:
        dump(orphan_candidates(e.store))
    return 0
