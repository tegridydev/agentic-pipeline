"""Bounded sqlite input reader."""
from __future__ import annotations
import sqlite3
import base64
from ..validation_primitives import sql_identifier
from ..contracts import ConfigError, PipelineError, parse_json
from ..security import defensive_sqlite

async def read_sqlite(ctx, p, cfg):
    if any((p.with_name(p.name + suffix).exists() or p.with_name(p.name + suffix).is_symlink() for suffix in ('-wal', '-shm', '-journal'))):
        raise PipelineError('SQLite source must be a closed, checkpointed snapshot')
    table = cfg.get('table', 'records')
    if not sql_identifier(table):
        raise ConfigError('Invalid SQLite table')
    db = sqlite3.connect(p.as_uri() + '?mode=ro&immutable=1', uri=True)
    db.row_factory = sqlite3.Row
    try:
        defensive_sqlite(db, untrusted=True)
        if table.lower().startswith('sqlite_') or not any((r['schema'] == 'main' and r['name'] == table and (r['type'] == 'table') for r in db.execute('PRAGMA table_list'))):
            raise PipelineError('Only ordinary user SQLite tables supported')
        if any((r['hidden'] != 0 for r in db.execute('PRAGMA table_xinfo("' + table + '")'))):
            raise PipelineError('Generated or hidden SQLite columns are not supported')
        db.set_authorizer(lambda action, a, b, schema, source: sqlite3.SQLITE_OK if action == sqlite3.SQLITE_SELECT and source is None or (action == sqlite3.SQLITE_READ and a == table and (schema == 'main') and (source is None)) else sqlite3.SQLITE_DENY)
        for row in db.execute('SELECT * FROM "' + table + '"'):
            value = {key: ({"$sqlite_blob_base64": base64.b64encode(item).decode("ascii")} if isinstance(item, bytes) else item) for key, item in dict(row).items()}
            yield (parse_json(value['json']) if set(value) == {'json'} and isinstance(value['json'], str) else value)
    finally:
        db.close()
