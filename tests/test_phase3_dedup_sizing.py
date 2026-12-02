"""Verify streaming deduplication semantics and explicit checkpoint sizing."""
import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
from agentic_pipeline.contracts import Limits, canonical
from agentic_pipeline.processors import normalise_record, transform


@pytest.mark.parametrize('fields,encoded', [(None, False), (None, True), (['key'], False)])
def test_dedup_first_occurrence_and_exact_keys(tmp_path, fields, encoded):
    records = [{'key': 1}, {'key': 1.0}, {'key': True}, {'key': 1},
               {'key': {'nested': ['x', None]}}, {'key': {'nested': ['x', None]}},
               {'key': None}, {}, {'key': 'λ' * 70000}, {'key': 'λ' * 70000},
               {'key': 1}, {'key': 1, 'other': 'first'}, {'key': 1, 'other': 'second'},
               1, 1.0, True, 1]
    cfg = {} if fields is None else {'fields': fields}
    expected = {}
    for row in records:
        key = canonical([row.get(k) for k in fields]) if fields and isinstance(row, dict) else canonical(row)
        expected.setdefault(key, row)
    async def source():
        for row in records:
            yield row
    async def run():
        ctx = SimpleNamespace(store=SimpleNamespace(home=tmp_path), limits=Limits())
        return [r async for r in transform(ctx, source(), cfg, 'deduplicate', encoded_full_dedup=encoded)]
    actual = asyncio.run(run())
    assert actual == ([(k + '\n').encode() for k in expected] if encoded else list(expected.values()))
    if not encoded:
        assert list(map(canonical, actual)) == list(map(canonical, expected.values()))
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('row, expected', [({'a': ' \t x\n y ', 'b': ['  x  '], 'c': 1.0}, {'a': 'x y', 'b': ['  x  '], 'c': 1.0}), ('  a\n b  ', 'a b'), (None, None), (True, True), (['  x  '], ['  x  '])])
def test_normalisation_contract(row, expected):
    assert canonical(normalise_record(row)) == canonical(expected)


@pytest.mark.parametrize('batch_size', [1, 7, 100, 1000, 5000, 10000])
def test_checkpoint_sizing(batch_size):
    spec = importlib.util.spec_from_file_location('scale', Path(__file__).resolve().parents[1] / 'benchmarks/scale.py')
    scale = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scale)
    rows = asyncio.run(scale.sample('batch', 101, 4, batch_size=batch_size))
    assert rows[0]['output_verified']
    assert rows[0]['checkpoint_commits'] == (101 + batch_size - 1) // batch_size
