"""Bounded materialised analytics and streaming dataset profiles."""
from __future__ import annotations
import math
from ..contracts import PipelineError, BudgetError, canonical, parse_json

async def materialised(ctx, records, cfg, kind):
    items = []
    item_bytes = 0
    import statistics
    async for row in records:
        if not isinstance(row, dict) or cfg['field'] not in row:
            raise PipelineError('Missing analytical field')
        value = row[cfg['field']]
        if kind == 'statistics' and (type(value) not in (int, float) or not math.isfinite(value)):
            raise PipelineError('Statistics require finite numbers')
        item = row if kind == 'sort' else value
        item_bytes += len(canonical(item).encode())
        if len(items) >= cfg.get('max_items', 10000) or item_bytes > min(ctx.limits.max_bytes, 16 * 1024 ** 2):
            raise BudgetError('Materialised analytics limit')
        items.append(item)
    if kind == 'sort':
        try:
            items.sort(key=lambda r: r[cfg['field']], reverse=cfg.get('descending', False))
        except TypeError:
            raise PipelineError('Incomparable sort values') from None
        for row in items:
            yield row
    elif kind == 'group':
        from collections import Counter
        for key, n in sorted(Counter((canonical(v) for v in items)).items()):
            yield {'value': parse_json(key), 'count': n}
    elif items:
        yield {'count': len(items), 'mean': statistics.mean(items), 'median': statistics.median(items), 'population_stdev': statistics.pstdev(items), 'min': min(items), 'max': max(items)}
    else:
        yield {'count': 0}
    return

async def profile(ctx, records, cfg):
    count = 0
    missing = {}
    types = {}
    numeric = {}
    async for row in records:
        count += 1
        if not isinstance(row, dict):
            raise PipelineError('Profile requires object records')
        for key, value in row.items():
            if key not in types and len(types) >= 1000:
                raise BudgetError('Too many profile fields')
            types.setdefault(key, {})
            t = type(value).__name__
            types[key][t] = types[key].get(t, 0) + 1
            if value is None or value == '':
                missing[key] = missing.get(key, 0) + 1
            if type(value) in (int, float) and math.isfinite(value):
                state = numeric.setdefault(key, [0, 0.0, value, value])
                state[0] += 1
                state[1] += (value - state[1]) / state[0]
                state[2] = min(state[2], value)
                state[3] = max(state[3], value)
    yield {'records': count, 'fields': {k: {'types': v, 'missing': count - sum(v.values()) + missing.get(k, 0), 'numeric': dict(zip(('count', 'mean', 'min', 'max'), numeric[k])) if k in numeric else None} for k, v in types.items()}}
