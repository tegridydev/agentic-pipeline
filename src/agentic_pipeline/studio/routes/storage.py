"""Studio storage operations."""
from __future__ import annotations
import uuid, os
from pathlib import Path
from ...contracts import ConfigError, parse_json
from ...backends import settings, OPTIONS, atomic_json
from ...security import safe_path
from ...storage import Store


def get_storage(self, data):
    return {'settings': settings(self.root), 'options': OPTIONS, 'execution': 'sqlite', 'artifacts': 'filesystem'}


def post_storage(self, data):
    with self.lock:
        if self.status()['busy'] or self.status()['worker']:
            raise ConfigError('Stop runs and automation worker before changing storage')
        if set(data) != OPTIONS.keys() or any((v not in OPTIONS[k] for k, v in data.items())) or (data['retrieval'] == 'fts5' and data['memory'] != 'sqlite'):
            raise ConfigError('Invalid storage settings')
        if data['retrieval'] == 'fts5':
            import sqlite3
            from contextlib import closing
            with closing(sqlite3.connect(':memory:')) as db:
                db.execute('CREATE VIRTUAL TABLE probe USING fts5(value)')
        # Explicit connectivity test before enabling optional services.
        if data['memory'] == 'postgresql' or data['cache'] in ('redis', 'valkey'):
            from ...database_adapters import PostgresMemory, RedisCache
            from types import SimpleNamespace
            store = SimpleNamespace(root=self.root)
            if data['memory'] == 'postgresql':
                PostgresMemory(store).test()
            if data['cache'] in ('redis', 'valkey'):
                cache = RedisCache(store)
                try:
                    cache.test()
                finally:
                    cache.close()
        atomic_json(safe_path(self.root, 'storage.json'), data)
    return {'saved': True, 'note': 'Existing backend data is retained, not migrated.'}


def post_import(self, data):
    import base64
    from ...processors import FORMATS
    filename = data['name']
    if not isinstance(filename, str) or not filename or len(filename) > 255 or (Path(filename).name != filename) or filename.startswith('.'):
        raise ConfigError('Invalid import filename')
    safe_path(self.root, filename)  # Apply sensitive-name policy before renaming.
    suffix = Path(filename).suffix.lower()
    if suffix[1:] not in FORMATS - {'directory', 'artifact', 'inline'}:
        raise ConfigError('Unsupported input format')
    payload = base64.b64decode(data['content'], validate=True)
    if len(payload) > 1024 ** 2:
        raise ConfigError('Browser imports limited to 1 MiB; use workspace paths for larger files')
    folder = safe_path(self.root, 'input/imported')
    folder.mkdir(exist_ok=True)
    relative = 'input/imported/' + uuid.uuid4().hex + suffix
    target = safe_path(self.root, relative)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0), 0o600)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(payload)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return {'path': relative}


def history(self, method, path, data):
    store = Store(self.root, journal_only=True)
    try:
        if path == '/runs':
            return store.run_rows(200)
        if path.startswith('/runs/'):
            parts = path.split('/')
            rid = parts[2]
            r = store.run(rid)
            if len(parts) == 4 and parts[3] == 'status':
                return {'id': rid, 'pipeline': r['pipeline'], 'status': r['status'], 'nodes': store.node_statuses(rid)}
            if len(parts) != 3:
                raise ConfigError('Unknown run operation')
            r['snapshot'] = parse_json(r['snapshot'])
            r['nodes'] = list(store.node_rows(rid).values())
            r['counters'] = store.counters(rid)
            return r
        if path == '/artifacts':
            return store.artifact_rows(200)
        if path.startswith('/artifacts/'):
            a = store.descriptor(path.split('/')[-1], verify=False)
            with store.open_blob(a) as f:
                store.verify(a, f)
                raw = f.read(65536)
            return {'preview': raw.decode('utf-8', errors='replace'), 'truncated': a.size > len(raw), 'artifact': a.dict()}
        if path == '/storage/backup':
            return store.backup_journal(data['path'])
        if path == '/control':
            if data['action'] not in ('pause', 'cancel'):
                raise ConfigError('Invalid control')
            return {'action': store.control(data['id'], data['action'])}
    finally:
        store.close()
