"""Targeted deterministic processor benchmark; compare the same script on two checkouts."""
import argparse
import asyncio
import json
import platform
from pathlib import Path
from statistics import median
import sqlite3
import sys
import tempfile
import time
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from agentic_pipeline import __version__
from agentic_pipeline.contracts import Limits
from agentic_pipeline.processors import transform


async def sample(kind, count, folder):
    cfg = {'filter': {'field': 'key', 'equals': {'code': 7, 'labels': ['a', 'b']}},
           'deduplicate': {'fields': ['id']},
           'retrieve': {'query': 'needle', 'limit': 10}}[kind]
    async def records():
        for i in range(count):
            yield {'id': i // 2, 'key': {'code': i % 10, 'labels': ['a', 'b']}, 'text': 'needle'}
    ctx = SimpleNamespace(store=SimpleNamespace(home=folder), limits=Limits())
    start = time.perf_counter()
    output = 0
    async for row in transform(ctx, records(), cfg, kind):
        if kind == 'filter' and row['key'] != cfg['equals']:
            raise RuntimeError('Incorrect filter result')
        if kind == 'deduplicate' and row['id'] != output:
            raise RuntimeError('Incorrect deduplication order')
        output += 1
    expected = {'filter': (count + 2) // 10, 'deduplicate': (count + 1) // 2, 'retrieve': min(10, count)}[kind]
    if output != expected:
        raise RuntimeError(f'Incorrect {kind} output count: {output} != {expected}')
    return time.perf_counter() - start


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--records', type=int, default=100000)
    parser.add_argument('--repeats', type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.records <= 1000000 or not 1 <= args.repeats <= 20:
        parser.error('Invalid workload size or repetitions')
    results = {}
    with tempfile.TemporaryDirectory() as folder:
        for kind in ('filter', 'deduplicate', 'retrieve'):
            samples = [asyncio.run(sample(kind, args.records, Path(folder))) for _ in range(args.repeats)]
            results[kind] = {'median_seconds': median(samples), 'samples_seconds': samples}
    print(json.dumps({'version': __version__, 'environment': {'python': platform.python_version(), 'sqlite': sqlite3.sqlite_version, 'platform': platform.platform()}, 'records': args.records, 'results': results}, indent=2))


if __name__ == '__main__':
    main()
