"""Studio workflows operations."""
from __future__ import annotations
import asyncio, uuid, hashlib
from pathlib import Path
from ...contracts import Pipeline, ConfigError, ident, canonical, parse_json, load_definition
from ...workflows import plan, GraphDraft
from ...backends import atomic_json
from ...security import safe_path
from ...application import models
from ...setup import create_json_once
from ...storage import Store
from ..assets import MAX_BODY


def get_draft(self, data):
    with self.lock:
        return self._draft()


def get_workflows(self, data):
    return self._workflows()


def get_workflow_files(self, data):
    return self._workflow_files()


def post_plan(self, data):
    p = plan(data['source'], data['objective'], data['destination'], model=data.get('model', 'tiny-classifier'), instruction=data.get('instruction', ''), scope=data.get('scope', 'Each record'), name=data.get('name', 'workflow'))
    e = self.engine()
    try:
        e.validate(p)
    finally:
        e.close()
    return {'pipeline': p.snapshot(), 'positions': GraphDraft(p).layout()}


def post_generate(self, data):
    from ...planner import generate
    from ...providers import make_provider, Model
    name = ident(data['model'])
    raw = models(self.root).get(name)
    if raw is None:
        raise ConfigError('Configure a local instruction-following model before generating workflows')
    model = Model.parse(raw)
    if model.external:
        raise ConfigError('AI drafting is local-only')
    with self.lock:
        if self.managed.status()['busy'] or self.status()['busy'] or self.status()['worker']:
            raise ConfigError('Stop active workflows and setup before drafting')
        if not self.planner_lock.acquire(blocking=False):
            raise ConfigError('A workflow draft is already being generated')
    try:
        p = asyncio.run(generate(make_provider(model), data))
    finally:
        self.planner_lock.release()
    e = self.engine()
    try:
        e.validate(p)
    finally:
        e.close()
    return {'pipeline': p.snapshot(), 'positions': GraphDraft(p).layout()}


def post_workflow_files_open(self, data):
    relative = data['path']
    if not isinstance(relative, str) or not relative.startswith('pipelines/') or Path(relative).suffix.lower() not in ('.json', '.toml') or relative.endswith('.studio.json'):
        raise ConfigError('Choose a JSON or TOML workflow under pipelines/')
    p = load_definition(safe_path(self.root, relative))
    e = self.engine()
    try:
        e.validate(p)
    finally:
        e.close()
    return {'pipeline': p.snapshot(), 'positions': GraphDraft(p).layout()}


def post_definitions_import(self, data):
    p = Pipeline.parse(data['pipeline'])
    e = self.engine()
    try:
        e.validate(p)
    finally:
        e.close()
    return {'pipeline': p.snapshot(), 'positions': GraphDraft(p).layout()}


def post_draft(self, data):
    # Drafts can be incomplete, but remain bounded and structurally validated.
    raw = data['draft']
    definition = raw['pipeline']
    if not isinstance(definition, dict):
        raise ConfigError('Invalid draft definition')
    empty = definition.get('nodes') == []
    p = Pipeline.parse({**definition, 'nodes': [{'id': 'placeholder', 'kind': 'input', 'config': {'format': 'inline', 'records': []}}]} if empty else definition)
    positions = raw.get('positions', {})
    ids = set() if empty else {n.id for n in p.nodes}
    snapshot = p.snapshot()
    if empty:
        snapshot['nodes'] = []
    if not empty and len(ids) != len(p.nodes) or not isinstance(positions, dict) or len(positions) > 256 or any((k not in ids or not isinstance(v, list) or len(v) != 2 or any((type(x) not in (int, float) or not -100000 <= x <= 100000 for x in v)) for k, v in positions.items())):
        raise ConfigError('Invalid draft node positions')
    with self.lock:
        store = Store(self.root, journal_only=True)
        try:
            with store.ownership(hashlib.sha256(b'studio-draft').hexdigest()[:32]):
                current = self._draft()
                if data.get('revision') != current['revision']:
                    raise ConfigError('Draft changed in another session; export your edits and reopen Studio before saving')
                payload = {'revision': uuid.uuid4().hex, 'draft': {'pipeline': snapshot, 'positions': positions}}
                if len(canonical(payload).encode()) > MAX_BODY:
                    raise ConfigError('Draft too large')
                atomic_json(self._draft_path(), payload)
        finally:
            store.close()
    return {'revision': payload['revision']}


def post_workflows(self, data):
    p = Pipeline.parse(data['pipeline'])
    name = ident(data['name'])
    positions = data.get('positions', {})
    node_ids = {n.id for n in p.nodes}
    if not isinstance(positions, dict) or len(positions) > 256 or any((k not in node_ids or not isinstance(v, list) or len(v) != 2 or any((type(x) not in (int, float) or not -100000 <= x <= 100000 for x in v)) for k, v in positions.items())):
        raise ConfigError('Invalid node positions')
    with self.lock:
        path = self._workflow_path(name)
        payload = {'pipeline': p.snapshot(), 'positions': positions}
        if data.get('replace') is True:
            atomic_json(path, payload)
        elif not create_json_once(path, payload):
            raise ConfigError('Workflow already exists; confirm replacement')
    return {'saved': True}


def get_saved(self, method, path, data):
    p = self._workflow_path(path.split('/')[-1])
    return parse_json(p.read_text()) if p.stat().st_size <= MAX_BODY else None
