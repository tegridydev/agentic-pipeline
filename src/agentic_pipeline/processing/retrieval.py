"""Bounded lexical retrieval; preserve deterministic ranking and tie order."""
from __future__ import annotations
from ..validation_primitives import word_tokens
import heapq
import re
from ..contracts import BudgetError, canonical

async def retrieve_records(ctx, records, cfg):
    count = 0
    heap = []
    query = set(word_tokens(cfg.get('query', '').casefold()))
    async for row in records:
        count += 1
        raw = canonical(row)
        score = len(query & set(word_tokens(raw.casefold())))
        if score:
            if len(raw.encode()) > min(ctx.limits.max_bytes, 262144):
                raise BudgetError('Retrieval record too large')
            item = (score, -count, row)
            heapq.heappush(heap, item)
            if len(heap) > cfg.get('limit', 5):
                heapq.heappop(heap)
    for score, idx, row in sorted(heap, reverse=True):
        yield {'score': score, 'source_record': -idx, 'record': row}
