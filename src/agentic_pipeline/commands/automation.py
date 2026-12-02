"""Automation command handlers."""

from __future__ import annotations
from ..application import definition
from .output import dump


def automations(root, args):
    from ..automation import Automations, worker
    if args.action == 'worker':
        worker(root)
        return 0
    a = Automations(root)
    try:
        if args.action == 'list':
            dump(a.list())
        elif args.action == 'attempts':
            dump(a.attempts())
        elif args.action == 'add':
            a.add(args.name, definition(root, args.pipeline), mode=args.mode, minutes=args.minutes, folder=args.folder, pattern=args.pattern, input_id=args.input, at=args.at, days=args.days)
        elif args.action in ('enable', 'disable'):
            a.enable(args.name, args.action == 'enable')
        elif args.action == 'delete':
            a.delete(args.name)
        else:
            a.tick()
    finally:
        a.close()
    return 0
