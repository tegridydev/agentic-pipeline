"""Models command handlers."""

from __future__ import annotations
import asyncio
import sys
from ..contracts import PipelineError
from ..application import models
from .output import dump


def local_test(root, args):
    from ..local_model import evaluate
    dump(evaluate())
    return 0

def agents(root, args):
    from ..templates import ROLES
    dump(ROLES)
    return 0

def managed_ai(root, args):
    from ..managed_ai import Manager
    from ..setup import initialise
    import time
    initialise(root)
    manager = Manager(root)
    try:
        if args.action == 'install':
            if not sys.stdin.isatty():
                raise PipelineError('Interactive approval required; use Studio or a terminal')
            plan = manager.plan(args.model)
            dump(plan)
            if input('Review source, licence and digests. Download and run this local AI? [y/N] ').strip().lower() != 'y':
                return 0
            manager.start(plan_id=plan['id'], approved=True)
        else:
            manager.start(restart=True)
        previous = None
        while True:
            state = manager.status()
            phase = state['phase']
            if phase != previous:
                dump(state)
                previous = phase
            if not state['busy'] and (not state['running']):
                return 0 if phase in ('Stopped', 'Cancelled') else 3
            time.sleep(0.5)
    finally:
        manager.close()

def local_ai(root, args):
    from ..local_ai import model_catalogue, probe_runtime, pull_ollama, capability_probe, LMStudioManagement
    from ..providers import Model
    if args.action == 'catalogue':
        dump(model_catalogue(root))
    elif args.action == 'discover':
        dump(asyncio.run(probe_runtime(args.runtime, args.url, args.key_env)))
    elif args.action == 'pull':
        dump(asyncio.run(pull_ollama(args.name, expected_digest=args.digest, approved=args.approve_download)))
    elif args.action in ('lm-inventory', 'lm-load', 'lm-unload'):
        service = LMStudioManagement(args.url or 'http://127.0.0.1:1234/v1', args.key_env)
        dump(asyncio.run(service.inventory() if args.action == 'lm-inventory' else service.load(args.name, args.context) if args.action == 'lm-load' else service.unload(args.name)))
    else:
        raw = models(root).get(args.name)
        if raw is None:
            raise PipelineError('Unknown configured model')
        model = Model.parse(raw)
        if args.action == 'benchmark':
            from ..pipelinebench import benchmark
            result = asyncio.run(benchmark(model, args.limit))
            dump(result)
            return 0 if result['passed'] == result['executed'] else 3
        result = asyncio.run(capability_probe(model, args.mode))
        dump(result)
        return 0 if result['passed'] else 3
    return 0
