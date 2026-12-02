"""Extended streaming transforms and dispatch to bounded analytics."""
from __future__ import annotations
import hashlib
from ..contracts import PipelineError, BudgetError, canonical
from .analytics import materialised, profile
from .retrieval import retrieve_records

async def extra_transform(ctx, records, cfg, kind):
    if kind in ('sort', 'group', 'statistics'):
        async for row in materialised(ctx, records, cfg, kind):
            yield row
        return
    if kind == 'profile':
        async for row in profile(ctx, records, cfg):
            yield row
        return
    if kind == 'retrieve':
        async for row in retrieve_records(ctx, records, cfg):
            yield row
        return
    count = 0
    async for row in records:
        count += 1
        if kind == 'replace_text':
            if not isinstance(row, dict) or not isinstance(row.get(cfg['field']), str):
                raise PipelineError('Replacement requires text field')
            value = row[cfg['field']]
            size = len(value) + value.count(cfg['old']) * max(0, len(cfg['new']) - len(cfg['old']))
            if size > min(ctx.limits.max_bytes, 1000000):
                raise BudgetError('Replacement expansion limit')
            yield {**row, cfg['field']: value.replace(cfg['old'], cfg['new'])}
        elif kind == 'flatten':
            if not isinstance(row, dict):
                raise PipelineError('Flatten requires object')
            result = {}

            def visit(obj, prefix='', depth=0):
                if depth > 24:
                    raise BudgetError('Flatten depth limit')
                for k, v in obj.items():
                    key = prefix + k
                    if isinstance(v, dict) and v:
                        visit(v, key + '.', depth + 1)
                    else:
                        if key in result:
                            raise PipelineError('Flatten field collision')
                        result[key] = v
            visit(row)
            yield result
        elif kind == 'hash':
            yield {'sha256': hashlib.sha256(canonical(row).encode()).hexdigest(), 'record': row}
        elif kind == 'chunk':
            text = row.get('text') if isinstance(row, dict) else row
            if not isinstance(text, str):
                raise PipelineError('Chunk requires text')
            size = cfg.get('size', 1000)
            step = size - cfg.get('overlap', 0)
            for offset in range(0, len(text), step):
                yield {'text': text[offset:offset + size], 'source_record': count, 'offset': offset}
                if offset + size >= len(text):
                    break
        else:
            if not isinstance(row, dict):
                raise PipelineError('Transform requires object records')
            result = dict(row)
            if kind == 'fill_missing':
                for k, v in cfg['defaults'].items():
                    if result.get(k) is None or result.get(k) == '':
                        result[k] = v
            else:
                for k, t in cfg['types'].items():
                    if k not in result:
                        continue
                    v = result[k]
                    if t == 'boolean':
                        if str(v).lower() not in ('true', 'false', '1', '0'):
                            raise PipelineError('Invalid boolean')
                        result[k] = str(v).lower() in ('true', '1')
                    elif t == 'integer':
                        if type(v) is bool or (isinstance(v, float) and (not v.is_integer())):
                            raise PipelineError('Lossy integer conversion')
                        result[k] = int(v)
                    elif t == 'number':
                        result[k] = float(v)
                    else:
                        result[k] = str(v)
            yield result
