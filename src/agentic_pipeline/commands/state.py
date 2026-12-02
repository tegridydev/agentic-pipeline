"""State commands using an existing engine."""

from __future__ import annotations
from ..contracts import PipelineError
from .output import dump


def memory(root, args, e):
    from ..contracts import ident, parse_json
    scope = ident(args.scope)
    if args.action == 'list':
        dump(e.store.memory_list(scope, args.query))
    elif args.action == 'search':
        dump(e.store.memory_search(scope, args.query))
    elif args.action == 'prune':
        dump({'deleted': e.store.memory_prune(scope, args.age)})
    elif args.action == 'set':
        e.store.memory_set(scope, ident(args.key), parse_json(args.value))
        dump({'saved': True})
    else:
        dump({'deleted': e.store.memory_delete(scope, ident(args.key))})
    return 0

def cache(root, args, e):
    if args.action == 'list':
        dump(e.store.cache_rows())
    elif args.action == 'prune':
        if args.age is None and args.bytes is None:
            raise PipelineError('Specify an age or byte quota')
        dump(e.store.cache_prune(max_age_seconds=args.age, max_bytes=args.bytes))
    else:
        dump({'removed_entries': e.store.cache_clear()})
    return 0
