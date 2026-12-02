"""Atomic exports and format writers."""
from __future__ import annotations
import csv
import asyncio
import hashlib
from ..schemas import validate
import html
import os
import sqlite3
import tempfile
from pathlib import Path
from ..contracts import ConfigError, PipelineError, BudgetError, canonical, parse_json
from ..security import safe_path, csv_safe
from .formats import format_of, OUTPUTS, hash_file

async def export(ctx,records,cfg,*,sources=None):
    p=safe_path(ctx.root,cfg['path'],write=True)
    fmt=format_of(p,cfg)
    if fmt not in OUTPUTS:
        raise ConfigError('Unsupported output format')
    p.parent.mkdir(parents=True,exist_ok=True)
    if p.exists():
        raise PipelineError('Output already exists; overwrite refused')
    fd,name=tempfile.mkstemp(dir=p.parent,prefix='.partial-')
    tmp=Path(name)
    os.close(fd)
    count=0
    digest=None
    try:
        if fmt=='jsonl' and sources is not None:
            # JSONL artifacts already contain canonical, newline-terminated records.
            # Verify each source while copying; never publish partially verified bytes.
            total=0
            output_hash=hashlib.sha256()
            with tmp.open('wb') as f:
                for a in sources:
                    source_hash=hashlib.sha256()
                    size=rows=0
                    with ctx.store.open_blob(a) as source:
                        while chunk:=source.read(262144):
                            size+=len(chunk)
                            rows+=chunk.count(b'\n')
                            total+=len(chunk)
                            if total>ctx.limits.max_bytes:
                                raise BudgetError('Export size limit')
                            source_hash.update(chunk)
                            output_hash.update(chunk)
                            f.write(chunk)
                            await asyncio.sleep(0)
                    ctx.store.check_blob(a,source_hash.hexdigest(),size,rows)
                    count+=rows
                f.flush()
                os.fsync(f.fileno())
            digest=output_hash.hexdigest()
        else:
            count=await _write_export(ctx,tmp,records,fmt,cfg)
        if tmp.stat().st_size>ctx.limits.max_bytes:
            raise BudgetError('Export size limit')
        if ctx.store.control(ctx.rid)=='cancel':
            raise asyncio.CancelledError
        manifest={'path':cfg['path'],'records':count,'format':fmt,'sha256':digest or hash_file(tmp)}
        if ctx.node.output_schema:
            validate(manifest,ctx.node.output_schema)
        ctx.store.reserve(ctx.rid,[('records',1,ctx.limits.total_records),('bytes',len((canonical(manifest)+'\n').encode()),ctx.limits.total_bytes),('export_bytes',tmp.stat().st_size,ctx.limits.total_bytes)])
        from ..durability import publish_new
        publish_new(tmp,p)
        yield manifest
    finally:
        tmp.unlink(missing_ok=True)

async def _write_tabular(ctx, tmp, records, fmt, cfg):
    # The canonical artifact sorts object keys. Store source header separately,
    # and discover the union of fields without holding the dataset in RAM.
    explicit = cfg.get('columns')
    header = list(explicit or [])
    if explicit is None and len(ctx.node.depends_on) == 1:
        header = ctx.store.meta(ctx.rid, 'tabular_header:'+ctx.node.depends_on[0]) or []
    known = set(header)
    observed = set()
    total = count = 0
    def cell(value):
        if not isinstance(value, (str,int,float,bool)) and value is not None:
            value = canonical(value)
        return csv_safe(value) if cfg.get('csv_mode','spreadsheet') == 'spreadsheet' else value
    with tempfile.TemporaryFile(mode='w+b', dir=tmp.parent) as spool:
        async for row in records:
            if not isinstance(row,dict):
                raise PipelineError('Tabular output requires object records')
            observed.update(row)
            for key in row:
                if key not in known:
                    if explicit is not None:
                        raise PipelineError('Record contains fields outside configured columns')
                    known.add(key)
                    header.append(key)
            if len(header)>10000:
                raise BudgetError('Tabular column limit')
            raw=(canonical(row)+'\n').encode('utf-8')
            total+=len(raw); count+=1
            if total>ctx.limits.max_bytes or count>ctx.limits.max_records:
                raise BudgetError('Tabular spool limit')
            spool.write(raw)
            if count%256==0:
                await asyncio.sleep(0)
        # Direct CSV input header describes even a zero-record table.
        if explicit is None and count:
            header=[key for key in header if key in observed]
        spool.seek(0)
        with tmp.open('w', encoding='utf-8', newline='') as f:
            writer=csv.writer(f, delimiter='\t' if fmt=='tsv' else ',')
            if header:
                safe_header=[cell(key) for key in header]
                if len(set(safe_header))!=len(safe_header): raise PipelineError('Tabular headers collide after spreadsheet sanitisation')
                writer.writerow(safe_header)
            for index,line in enumerate(spool,1):
                row=parse_json(line.decode('utf-8'))
                writer.writerow([cell(row.get(key)) for key in header])
                if index%256==0:
                    f.flush()
                    if tmp.stat().st_size>ctx.limits.max_bytes:
                        raise BudgetError('Export size limit')
                    await asyncio.sleep(0)
            f.flush()
            os.fsync(f.fileno())
    return count


async def _write_export(ctx,tmp,records,fmt,cfg):
    if fmt in ('csv','tsv'):
        return await _write_tabular(ctx,tmp,records,fmt,cfg)
    db=None
    count=0
    try:
        if fmt=='sqlite':
            db=sqlite3.connect(tmp)
            db.execute('CREATE TABLE records(json TEXT NOT NULL)')
        with tmp.open('a',encoding='utf-8',newline='') as f:
            if fmt=='json':
                f.write('[')
            if fmt=='html':
                f.write('<!doctype html><meta charset="utf-8"><title>Pipeline output</title><pre>')
            async for row in records:
                if fmt=='json':
                    f.write((',' if count else '')+canonical(row))
                elif fmt=='jsonl':
                    f.write(canonical(row)+'\n')
                elif fmt=='html':
                    f.write(html.escape(canonical(row))+'\n')
                elif fmt=='sqlite':
                    db.execute('INSERT INTO records VALUES(?)',(canonical(row),))
                else:
                    f.write((str(row.get('text',canonical(row))) if isinstance(row,dict) else str(row))+'\n')
                count+=1
                if count%256==0:
                    f.flush()
                    if tmp.stat().st_size>ctx.limits.max_bytes:
                        raise BudgetError('Export size limit')
                    await asyncio.sleep(0)
            if fmt=='json':
                f.write(']')
            if fmt=='html':
                f.write('</pre>')
            f.flush()
            os.fsync(f.fileno())
        if db:
            db.commit()
            db.close()
            db=None
            with tmp.open("rb") as finished:
                os.fsync(finished.fileno())
        return count
    finally:
        if db:
            db.close()
