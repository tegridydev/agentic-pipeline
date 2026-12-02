"""Bounded deterministic joins."""
from __future__ import annotations
import asyncio
from ..contracts import PipelineError, BudgetError, canonical
from ..schemas import validate
from ..validation_primitives import signed_number

def join_key(value, policy):
    if policy == "string":
        if type(value) not in (str, int):
            raise PipelineError("String join requires string or integer key")
        value = str(value)
    elif policy == "integer":
        if isinstance(value,str) and len(value)<=100 and signed_number(value, decimal=False):
            value = int(value)
        if type(value) is not int:
            raise PipelineError("Integer join requires integral key")
    return canonical(value)

async def join_records(ctx, sources, cfg, input_schema=None):
    """Bounded hash join. Dependencies define left/right; preserve duplicate matches."""
    index = {}
    size = 0
    policy = cfg.get("key_type", "exact")
    right_types = set()
    left_types = set()
    match_count = 0
    for i, row in enumerate(ctx.store.records(sources[1])):
        if i >= cfg.get('max_right_records', 10000):
            raise BudgetError('Join right-side record limit')
        if input_schema:
            validate(row, input_schema)
        if not isinstance(row, dict) or cfg['right_key'] not in row:
            raise PipelineError('Missing right join key')
        size += len(canonical(row).encode())
        if size > min(ctx.limits.max_bytes, 16 * 1024 ** 2):
            raise BudgetError('Join right-side byte limit')
        right_types.add(type(row[cfg['right_key']]).__name__)
        index.setdefault(join_key(row[cfg['right_key']], policy), []).append(row)
        if i % 256 == 0:
            await asyncio.sleep(0)
    for i, left in enumerate(ctx.store.records(sources[0])):
        if input_schema:
            validate(left, input_schema)
        if not isinstance(left, dict) or cfg['left_key'] not in left:
            raise PipelineError('Missing left join key')
        left_types.add(type(left[cfg['left_key']]).__name__)
        matches = index.get(join_key(left[cfg['left_key']], policy), [])
        match_count += len(matches)
        if not matches and cfg.get('mode', 'inner') == 'left':
            yield {'left': left, 'right': None}
        for j, right in enumerate(matches):
            if j % 256 == 0:
                await asyncio.sleep(0)
            yield {'left': left, 'right': right}
        if i % 256 == 0:
            await asyncio.sleep(0)
    if not match_count:
        ctx.event('join.no_matches', {'left_types': sorted(left_types), 'right_types': sorted(right_types), 'key_type': policy})
        if cfg.get('require_matches'):
            raise PipelineError('Join produced no matches')
