"""Local release acceptance regressions; never use public listeners or real data."""
import threading

import pytest

from agentic_pipeline import preflight, terminal
from agentic_pipeline.contracts import PipelineError
from agentic_pipeline.security import safe_path
from agentic_pipeline.web_api import StudioServer
from test_security_boundaries import server, request


def test_partial_audit_is_not_shown_as_ok(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(preflight, 'advisory_scan', lambda _: {
        'status': 'queried', 'checked': 3, 'total': 3, 'findings': []})
    monkeypatch.setattr(preflight, 'freshness', lambda *_: [])
    report = preflight.preflight(tmp_path, online=True)
    assert not report['dependency_coverage_complete']
    assert any('Frontend development dependency graph' in reason for reason in report['coverage_reasons'])
    terminal.show_preflight(terminal.Console(), report, online_only=True)
    output = capsys.readouterr().out
    assert 'PARTIAL Live advisories' in output
    assert 'OK     Live advisories' not in output
    assert 'Advisory coverage: incomplete' in output
    assert 'Python package inventory' not in output


def test_failed_advisory_and_registry_reasons(tmp_path, monkeypatch):
    monkeypatch.setattr(preflight, 'advisory_scan', lambda _: {
        'status': 'unavailable or incomplete', 'checked': 2, 'total': 5,
        'error': 'TimeoutError', 'findings': []})
    monkeypatch.setattr(preflight, 'freshness', lambda *_: [
        {'name': 'uv', 'status': 'unavailable', 'error': 'TimeoutError'}])
    report = preflight.preflight(tmp_path, online=True)
    assert not report['ready']
    assert any('2/5' in reason and 'TimeoutError' in reason for reason in report['coverage_reasons'])
    assert any('Version lookup unavailable: uv' in reason for reason in report['coverage_reasons'])


@pytest.mark.parametrize('path', ['.venv/lib/data.json', 'input/venv/data.json', 'input/node_modules/package.json', 'input/__pycache__/data.json', 'input/.pytest_cache/data.json'])
def test_generated_package_and_cache_trees_blocked(tmp_path, path):
    with pytest.raises(PipelineError, match='Sensitive path blocked'):
        safe_path(tmp_path, path)


def test_local_favicon_and_no_remote_host(server):
    assert server.server_address[0] == '127.0.0.1'
    status, headers, body = request(server, 'GET', '/favicon.svg')
    assert status == 200 and headers['Content-Type'] == 'image/svg+xml'
    assert b'<svg' in body and b'<script' not in body
    assert request(server, 'GET', '/', extra={'Host':'example-8765.app.github.dev'})[0] == 403
    assert request(server, 'GET', '/api/v1/nodes', extra={'Origin':'https://example-8765.app.github.dev'})[0] == 403
    assert request(server, 'GET', '/api/v1/nodes', extra={'Host':'example-8765.app.github.dev', 'X-Forwarded-Host':server.origin.removeprefix('http://')})[0] == 403


def test_shutdown_drains_worker_before_closing_managed_runtime(tmp_path):
    host = StudioServer(tmp_path)
    finished = threading.Event()
    def worker():
        assert host.service.worker_stop.wait(3)
        finished.set()
    host.service.worker_thread = threading.Thread(target=worker, daemon=True)
    host.service.worker_thread.start()
    actual_close = host.service.managed.close
    def close():
        assert finished.is_set()
        actual_close()
    host.service.managed.close = close
    host.server_close()
    assert finished.is_set() and not host.service.worker_thread.is_alive()
    with pytest.raises(PipelineError, match='closing'):
        host.service.request('GET', '/status', {})


def test_cli_workflow_available_in_studio(server):
    from agentic_pipeline.contracts import Pipeline
    from agentic_pipeline.editing import save_definition
    from agentic_pipeline.engine import Engine
    import json
    root=server.service.root
    p=Pipeline.parse({'id':'example','nodes':[{'id':'input','kind':'input','config':{'format':'inline','records':[{'a':1}]}}]})
    engine=Engine(root)
    try: save_definition(root,'pipelines/example.json',json.dumps(p.snapshot()),engine)
    finally: engine.close()
    assert request(server,'GET','/api/v1/workflow-files')[2]==['pipelines/example.json']
    status,_,data=request(server,'POST','/api/v1/workflow-files/open',{'path':'pipelines/example.json'})
    assert status==200 and data['pipeline']['id']=='example' and 'input' in data['positions']
    for path in ('models.json','pipelines/../models.json','/tmp/example.json'):
        assert request(server,'POST','/api/v1/workflow-files/open',{'path':path})[0]==400
