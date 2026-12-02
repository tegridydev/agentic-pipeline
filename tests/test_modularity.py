"""Public import, dispatch ownership and command policy regression tests."""
import argparse
import ast
from pathlib import Path
import subprocess
import sys
from unittest.mock import Mock

import pytest

from agentic_pipeline import cli, processors, terminal
from agentic_pipeline.application import models, definition, doctor
from agentic_pipeline.commands.parser import build_parser
from agentic_pipeline.processing import inputs, outputs, transforms, extended
from agentic_pipeline.terminal_ui.session import Session
from agentic_pipeline.terminal_ui.console import Console


def test_public_facades_keep_single_implementations():
    assert cli.models is models
    assert cli.definition is definition
    assert cli.doctor is doctor
    assert terminal.Session is Session
    assert terminal.Console is Console
    assert processors.ingest is inputs.ingest
    assert processors.export is outputs.export
    assert processors.transform is transforms.transform
    assert processors.extra_transform is extended.extra_transform


def test_command_catalogue_and_defaults():
    parser = build_parser()
    choices = next(a.choices for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    assert list(choices) == [
        'gui', 'init', 'setup', 'doctor', 'security-check', 'audit', 'sbom',
        'local-test', 'builder', 'agents', 'preflight', 'runtime-setup',
        'local-ai', 'managed-ai', 'automations', 'memory', 'cache', 'validate',
        'run', 'models', 'runs', 'artifacts', 'storage', 'workspace',
    ]
    assert not parser.parse_args(['run', 'fixture.json']).approve
    assert not parser.parse_args(['storage', 'reclaim']).apply
    assert not parser.parse_args(['storage', 'reclaim']).offline_confirm
    assert parser.parse_args(['storage', 'reclaim']).min_age == 86400
    assert not parser.parse_args(['runtime-setup']).approve_download


def test_runtime_gate_blocks_before_command_dispatch(tmp_path, monkeypatch):
    from agentic_pipeline import runtime_security
    monkeypatch.setattr(runtime_security, 'report', lambda: {'meets_reviewed_floors': False})
    dispatch = Mock(side_effect=AssertionError('Blocked command must not dispatch'))
    monkeypatch.setattr(cli, 'dispatch', dispatch)
    assert cli.main(['--root', str(tmp_path), 'run', 'fixture.json']) == 3
    dispatch.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_dispatch_closes_engine_on_failure(tmp_path, monkeypatch):
    from agentic_pipeline import engine
    from agentic_pipeline.commands import execution
    from agentic_pipeline.contracts import PipelineError
    instance = Mock()
    monkeypatch.setattr(engine, 'Engine', Mock(return_value=instance))
    monkeypatch.setattr(execution, 'workflow', Mock(side_effect=PipelineError('fixture')))
    args = build_parser().parse_args(['validate', 'fixture.json'])
    with pytest.raises(PipelineError, match='fixture'):
        cli.dispatch(tmp_path, args)
    instance.close.assert_called_once_with()


def test_cli_import_does_not_load_engine_or_runtime_managers():
    src = Path(__file__).resolve().parents[1] / 'src'
    script = '''import sys
import agentic_pipeline.cli
for name in ('engine', 'web_api', 'managed_ai', 'terminal'):
    assert 'agentic_pipeline.' + name not in sys.modules
'''
    result = subprocess.run([sys.executable, '-c', script], cwd=src, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_shared_services_do_not_import_cli_configuration():
    root = Path(__file__).resolve().parents[1] / 'src/agentic_pipeline'
    # Prevent interface dependencies from returning to these shared services.
    for name in ('application.py', 'automation.py', 'managed_ai.py', 'web_api.py'):
        tree = ast.parse((root / name).read_text())
        assert not any(isinstance(n, ast.ImportFrom) and n.module in ('cli', 'agentic_pipeline.cli') for n in ast.walk(tree)), name


@pytest.mark.parametrize('fmt, reader', [('csv', 'read_text'), ('xml', 'read_xml'), ('html', 'read_html'), ('sqlite', 'read_sqlite')])
def test_delegated_reader_closes_when_ingest_is_closed(tmp_path, monkeypatch, fmt, reader):
    import asyncio
    from types import SimpleNamespace
    from agentic_pipeline.contracts import Limits
    path = tmp_path / f'fixture.{fmt}'
    path.touch()
    closed = []

    async def fake_reader(*args):
        try:
            yield {'a': 1}
            yield {'a': 2}
        finally:
            closed.append(True)

    monkeypatch.setattr(inputs, reader, fake_reader)
    ctx = SimpleNamespace(root=tmp_path, limits=Limits())

    async def check():
        stream = processors.ingest(ctx, {'path': path.name})
        assert await anext(stream) == {'a': 1}
        await stream.aclose()
        assert closed == [True]

    asyncio.run(check())
