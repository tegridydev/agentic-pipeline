"""Studio memory operations."""
from __future__ import annotations
import asyncio
from ...contracts import Pipeline, ConfigError, ident


def engine_request(self, method, path, data):
    e = self.engine()
    try:
        if method == 'POST':
            if path == '/validate':
                return {'order': e.validate(Pipeline.parse(data['pipeline']))}
            if path == '/memory/list':
                return e.store.memory_list(ident(data['scope']), data.get('query', ''))
            if path == '/memory/search':
                return e.store.memory_search(ident(data['scope']), data.get('query', ''))
            if path == '/memory/set':
                e.store.memory_set(ident(data['scope']), ident(data['key']), data['value'])
                return {'saved': True}
            if path == '/memory/delete':
                return {'deleted': e.store.memory_delete(ident(data['scope']), ident(data['key']))}
            if path == '/models/test':
                from ...providers import make_provider
                name = ident(data['name'])
                provider = e.providers.get(name) or make_provider(e.models[name])
                return asyncio.run(provider.discover())
        raise ConfigError('Unknown API operation')
    finally:
        e.close()
