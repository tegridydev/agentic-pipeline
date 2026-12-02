"""Streaming normalisation, exact deduplication and filtering."""
from __future__ import annotations
import os
import sqlite3
import tempfile
from pathlib import Path
from ..contracts import PipelineError, canonical
from ..security import defensive_sqlite
from ..schemas import validate
from .validation import EXTRA_PROCESSORS
from .extended import extra_transform

def normalise_record(row):
    """Shared stateless normalisation for streaming and checkpoint execution."""
    if isinstance(row,dict):
        return {k:' '.join(v.split()) if isinstance(v,str) else v for k,v in row.items()}
    if isinstance(row,str):
        return ' '.join(row.split())
    return row


async def transform(ctx,records,cfg,kind,*,encoded_full_dedup=False):
    if kind in EXTRA_PROCESSORS:
        async for row in extra_transform(ctx,records,cfg,kind):
            yield row
        return
    seen=None
    tmp=None
    last_key=None
    try:
        if kind=='deduplicate':
            # A single B-tree stores exact keys; no separate rowid index.
            fd,name=tempfile.mkstemp(dir=ctx.store.home,prefix=".dedup-")
            os.close(fd)
            tmp=Path(name)
            seen=sqlite3.connect(tmp)
            defensive_sqlite(seen)
            seen.execute('CREATE TABLE seen(key TEXT PRIMARY KEY) WITHOUT ROWID')
            # Reuse one cursor rather than allocating a new one per record.
            insert=seen.cursor().execute
        expected=canonical(cfg['equals']) if kind=='filter' else None
        async for row in records:
            if kind=='normalise':
                yield normalise_record(row)
            elif kind=='deduplicate':
                key=canonical([row.get(k) for k in cfg['fields']]) if 'fields' in cfg and isinstance(row,dict) else canonical(row)
                # Consecutive exact keys are already known to exist in SQLite.
                # Retain only one bounded key, never approximate membership.
                if key==last_key:
                    continue
                last_key=key if len(key)<=65536 else None
                if insert('INSERT OR IGNORE INTO seen VALUES(?)',(key,)).rowcount:
                    yield (key+'\n').encode() if encoded_full_dedup else row
            elif kind=='select':
                if not isinstance(row,dict):
                    raise PipelineError('Select requires object records')
                yield {k:row[k] for k in cfg['fields'] if k in row}
            elif kind=='filter':
                if isinstance(row,dict) and cfg['field'] in row and canonical(row[cfg['field']])==expected:
                    yield row
            elif kind=='rename':
                if not isinstance(row,dict):
                    raise PipelineError('Rename requires object records')
                new={cfg['mapping'].get(k,k):v for k,v in row.items()}
                if len(new)!=len(row):
                    raise PipelineError('Rename field collision')
                yield new
            elif kind=='validate':
                validate(row,cfg['schema'])
                yield row
            else:
                yield row
    finally:
        if seen:
            seen.close()
        if tmp:
            tmp.unlink(missing_ok=True)
