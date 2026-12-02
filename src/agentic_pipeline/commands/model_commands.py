"""Model_Commands commands using an existing engine."""

from __future__ import annotations
import asyncio
from ..contracts import PipelineError
from .output import dump


def configured_models(root, args, e):
    from ..editing import save_model
    from ..providers import make_provider
    from ..local_model import evaluate
    if args.action == 'list':
        dump(sorted(set(e.models) | set(e.providers)))
    elif args.action == 'set':
        from ..contracts import parse_json
        if args.name == 'tiny-classifier':
            raise PipelineError('Reserved model name')
        save_model(root, args.name, parse_json(args.config), replace=args.replace)
        dump({'saved': True})
    else:
        if args.name not in e.models and args.name not in e.providers:
            raise PipelineError('Unknown model')
        provider = e.providers[args.name] if args.name in e.providers else make_provider(e.models[args.name])

        async def probe():
            found = await provider.discover()
            if not args.infer:
                return found
            if args.name == 'tiny-classifier':
                return evaluate()
            from ..schemas import validate
            from ..contracts import parse_json
            schema = {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}, 'required': ['ok'], 'additionalProperties': False}
            result = await provider.chat([{'role': 'user', 'content': 'Return exactly one JSON object: {"ok": true}.'}], tools=[], schema=schema, max_tokens=64)
            value = parse_json(result['message']['content'])
            validate(value, schema)
            if value != {'ok': True}:
                raise PipelineError('Inference probe returned incorrect value')
            return {'discovered': found, 'inference': 'passed', 'result': value}
        dump(asyncio.run(probe()))
    return 0
