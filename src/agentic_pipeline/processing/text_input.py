"""Bounded text input reader."""
from __future__ import annotations
import csv
import threading

_CSV_LOCK = threading.Lock()

def csv_next(reader, limit):
    with _CSV_LOCK:
        old = csv.field_size_limit(limit)
        try:
            return next(reader)
        finally:
            csv.field_size_limit(old)
from ..contracts import ConfigError, PipelineError, BudgetError, parse_json
from ..security import open_input
from .formats import FORMATS


def bad_record(ctx, cfg, offset, value, code):
    if cfg.get('on_invalid_record','stop')!='quarantine':
        raise PipelineError(code)
    ctx.store.quarantine_input(ctx.rid,ctx.node.id,offset,value,code,ctx.node.max_failed_records)
    ctx.event('input.quarantined', {'offset':offset,'code':code})


async def read_text(ctx, p, cfg, fmt):
    if fmt not in FORMATS:
        raise ConfigError('Unsupported input format')
    with open_input(ctx.root,p,encoding=cfg.get('encoding','utf-8-sig'),newline='') as f:
        if fmt in ('csv','tsv'):
            reader=csv.reader(f, delimiter='\t' if fmt=='tsv' else ',', strict=True)
            limit=min(ctx.limits.max_bytes, 8*1024**2)
            try:
                header=csv_next(reader, limit)
            except StopIteration:
                raise PipelineError('Missing or duplicate headers') from None
            except csv.Error:
                raise PipelineError('Invalid CSV header or field exceeds limit') from None
            if not header or len(set(header))!=len(header):
                raise PipelineError('Missing or duplicate headers')
            if hasattr(ctx, 'node') and hasattr(ctx.store, 'meta'):
                ctx.store.meta(ctx.rid, 'tabular_header:'+ctx.node.id, header)
            offset=0
            while True:
                try:
                    values=csv_next(reader, limit)
                except StopIteration:
                    break
                except csv.Error:
                    raise PipelineError('Invalid CSV record or field exceeds limit') from None
                if not values:
                    continue
                offset+=1
                if len(values)!=len(header):
                    bad_record(ctx,cfg,offset,{'values':values,'expected_columns':len(header)},'Malformed row')
                    continue
                yield dict(zip(header, values))
        elif fmt=='jsonl':
            for offset,line in enumerate(f,1):
                if line.strip():
                    try:
                        row=parse_json(line)
                    except (ValueError, ConfigError, UnicodeError):
                        if cfg.get('on_invalid_record','stop')=='stop':
                            raise PipelineError('Invalid JSONL record') from None
                        bad_record(ctx,cfg,offset,{'raw_line':line},'Invalid JSONL record')
                        continue
                    yield row
        elif fmt=='json':
            # Small documents benefit from the C decoder's fast materialised path.
            # Large arrays trade a little parsing speed for bounded read-ahead.
            if p.stat().st_size <= 1024**2:
                raw=f.read(ctx.limits.max_bytes+1)
                if len(raw)>ctx.limits.max_bytes:
                    raise BudgetError('JSON input exceeds configured limit')
                data=parse_json(raw)
                for row in data if isinstance(data,list) else [data]:
                    yield row
            else:
                from ..json_stream import records as json_records
                for row in json_records(f,max_chars=ctx.limits.max_bytes):
                    yield row
        else:
            for line in f:
                yield {'text':line.rstrip('\r\n')}
