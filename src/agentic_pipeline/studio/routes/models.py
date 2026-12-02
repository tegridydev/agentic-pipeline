"""Studio models operations."""
from __future__ import annotations
import asyncio
from ...contracts import ConfigError, ident
from ...application import models
from ...editing import save_model
from ...setup import discover_local, configure_local


def get_managed_ai_status(self, data):
    return self.managed.status()


def get_local_ai(self, data):
    from ...local_ai import model_catalogue
    return model_catalogue(self.root)


def get_models(self, data):
    return {'names': ['tiny-classifier', *sorted(models(self.root))]}


def post_local_ai_probe(self, data):
    from ...local_ai import probe_runtime
    return asyncio.run(probe_runtime(data['runtime'], data.get('url'), data.get('key_env', '')))


def post_local_ai_llama_health(self, data):
    from ...local_ai import llama_health
    return asyncio.run(llama_health(data['url'], data.get('key_env', '')))


def post_local_ai_connect(self, data):
    from ...local_ai import local_config, capability_probe
    from dataclasses import asdict
    with self.lock:
        if self.managed.status()['busy'] or self.status()['busy'] or self.status()['worker'] or self.planner_lock.locked():
            raise ConfigError('Stop active workflows and setup before changing models')
        if data.get('offline_ack') is not True:
            raise ConfigError('Confirm that the local inference server is trusted and configured for offline operation')
        config = local_config(data['runtime'], data['model'], **data.get('options', {}))
        # Do not allow a discovered provider to silently replace a connection.
        save_model(self.root, data['name'], asdict(config), replace=data.get('replace') is True)
    return {'saved': True}


def post_local_ai_test(self, data):
    from ...local_ai import capability_probe
    from ...providers import Model
    name = ident(data['name'])
    raw = models(self.root).get(name)
    if raw is None:
        raise ConfigError('Select a configured language or embedding model')
    with self.lock:
        if self.managed.status()['busy'] or self.status()['busy'] or self.status()['worker']:
            raise ConfigError('Stop active workflows and setup before probing a model')
        if not self.planner_lock.acquire(blocking=False):
            raise ConfigError('Another model probe is active')
    try:
        return asyncio.run(capability_probe(Model.parse(raw), data.get('mode', 'json')))
    finally:
        self.planner_lock.release()


def post_local_ai_lm_inventory(self, data):
    from ...local_ai import LMStudioManagement
    return asyncio.run(LMStudioManagement(data['url'], data.get('key_env', ''), timeout=3).inventory())


def post_local_ai_lm_load(self, data):
    from ...local_ai import LMStudioManagement
    with self.lock:
        if self.managed.status()['busy'] or self.status()['busy'] or self.status()['worker'] or self.planner_lock.locked():
            raise ConfigError('Stop active workflows and setup before loading models')
        if data.get('approved') is not True:
            raise ConfigError('Explicit load approval required')
        return asyncio.run(LMStudioManagement(data['url'], data.get('key_env', '')).load(data['model'], data.get('context', 8192)))


def post_models_discover_local(self, data):
    return asyncio.run(discover_local())


def post_models_configure_local(self, data):
    with self.lock:
        if self.managed.status()['busy'] or self.status()['busy'] or self.status()['worker']:
            raise ConfigError('Stop runs, setup and worker before changing models')
        return configure_local(self.root, data['service'], data['model'], data['name'])


def post_models(self, data):
    with self.lock:
        if self.managed.status()['busy'] or self.status()['busy'] or self.status()['worker']:
            raise ConfigError('Stop runs, setup and worker before changing models')
        save_model(self.root, data['name'], data['config'], replace=data.get('replace') is True)
    return {'saved': True}


def manage(self, method, path, data):
    with self.lock:
        if self.status()['busy'] or self.status()['worker'] or self.planner_lock.locked():
            raise ConfigError('Stop active workflows and model probes before managing local AI')
        if path == '/managed-ai/plan':
            if data.get('online_ack') is not True:
                raise ConfigError('Approve online model metadata lookup')
            return self.managed.plan(data['tag'])
        if path == '/managed-ai/install':
            return self.managed.start(plan_id=data['plan_id'], approved=data.get('approved') is True)
        if path == '/managed-ai/restart':
            return self.managed.start(restart=True)
        if path == '/managed-ai/stop':
            return self.managed.stop()
        raise ConfigError('Unknown managed AI operation')
