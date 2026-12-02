"""Small acceptance fixtures for the larger benchmark harness."""
import asyncio
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('scale_benchmark', Path(__file__).resolve().parents[1] / 'benchmarks/scale.py')
scale = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scale)


@pytest.mark.parametrize('scenario', ['narrow', 'wide', 'batch', 'dag', 'cache'])
def test_scale_fixture(scenario):
    rows = asyncio.run(scale.sample(scenario, 101, 8))
    assert all(row['status'] == 'passed' and row['output_verified'] for row in rows)
    assert rows[0]['records'] == (1 if scenario == 'dag' else 101)
    if scenario == 'cache':
        assert [row['cache_hits'] for row in rows] == [0, 2]
    if scenario == 'dag':
        assert len(rows[0]['stage_seconds']) == 8


def test_scale_explicit_limits():
    assert scale.pipeline('narrow', 3_000_000, 4).limits.max_records == 3_000_000
    assert scale.pipeline('limit', 1_000_001, 4).limits.max_records == 1_000_000
    assert scale.pipeline('limit', 1_000_001, 4).limits.max_bytes == 128*scale.MIB
