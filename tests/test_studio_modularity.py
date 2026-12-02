"""Studio module inventory, transport boundaries and shared route ownership."""
from pathlib import Path
import http.client
import json
import re
import shutil
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from agentic_pipeline import web_api
from agentic_pipeline.asset_integrity import REQUIRED, check_assets
from agentic_pipeline.contracts import ConfigError
from agentic_pipeline.studio.assets import ASSETS, ASSET_FILES
from agentic_pipeline.studio.router import GET_ROUTES, POST_ROUTES, dispatch
from agentic_pipeline.studio.service import StudioService
from agentic_pipeline.studio.server import StudioServer

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'frontend/assets-manifest.json'


def test_public_facade_and_exact_routes():
    assert web_api.StudioService is StudioService
    assert web_api.StudioServer is StudioServer
    assert web_api.ASSET_FILES is ASSET_FILES
    assert len(GET_ROUTES) == 12
    assert len(POST_ROUTES) == 21
    assert all(callable(handler) for handler in [*GET_ROUTES.values(), *POST_ROUTES.values()])


def test_closing_and_managed_busy_guards():
    service = SimpleNamespace(closing=threading.Event(), managed=Mock())
    service.managed.status.return_value = {'busy': True}
    service.closing.set()
    with pytest.raises(ConfigError, match='closing'):
        dispatch(service, 'GET', '/nodes', {})
    service.closing.clear()
    for path in ('/generate', '/local-ai/probe', '/models', '/models/test'):
        with pytest.raises(ConfigError, match='Wait for local AI setup'):
            dispatch(service, 'POST', path, {})


def test_compiled_module_inventory_and_acyclic_imports():
    scripts = {p.relative_to(ASSETS).as_posix(): p for p in ASSETS.rglob('*.js')}
    assert set(scripts) == {p for p in REQUIRED if p.endswith('.js')}
    assert set(name for name, _ in ASSET_FILES.values()) == REQUIRED
    edges = {}
    for name, file in scripts.items():
        edges[name] = []
        for target in re.findall(r"(?m)^import[^\n]*\bfrom\s+['\"]([^'\"]+)['\"]", file.read_text()):
            assert target.startswith(('./', '../')), target
            resolved = (file.parent / target).resolve().relative_to(ASSETS).as_posix()
            assert resolved in scripts, resolved
            edges[name].append(resolved)
    visited = set()
    active = set()
    def visit(name):
        assert name not in active, f'Import cycle: {name}'
        if name in visited:
            return
        active.add(name)
        for dependency in edges[name]:
            visit(dependency)
        active.remove(name)
        visited.add(name)
    for name in scripts:
        visit(name)


def test_nested_asset_tampering_and_inventory_rejection(tmp_path):
    assets = tmp_path / 'web'
    shutil.copytree(ASSETS, assets)
    manifest = tmp_path / 'manifest.json'
    shutil.copyfile(MANIFEST, manifest)
    assert check_assets(assets, manifest)['passed']
    nested = assets / 'core/api.js'
    nested.write_bytes(nested.read_bytes() + b'\n// tampered')
    assert not check_assets(assets, manifest)['passed']
    shutil.copyfile(ASSETS / 'core/api.js', nested)
    receipt = json.loads(manifest.read_text())
    receipt['files']['unreviewed.js'] = '0' * 64
    manifest.write_text(json.dumps(receipt))
    assert not check_assets(assets, manifest)['passed']


def test_nested_symlink_directory_rejected(tmp_path):
    assets = tmp_path / 'web'
    shutil.copytree(ASSETS, assets)
    moved = tmp_path / 'core'
    (assets / 'core').rename(moved)
    try:
        (assets / 'core').symlink_to(moved, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip('Symlinks unavailable on this platform')
    assert not check_assets(assets, MANIFEST)['passed']


def test_all_shipped_assets_and_no_arbitrary_paths_over_http(tmp_path):
    with StudioServer(tmp_path) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            def request(path):
                client = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=5)
                try:
                    client.request('GET', path)
                    response = client.getresponse()
                    return response.status, dict(response.getheaders()), response.read()
                finally:
                    client.close()
            for path, (name, content_type) in ASSET_FILES.items():
                status, headers, content = request(path)
                assert status == 200, path
                assert content == (ASSETS / name).read_bytes()
                assert headers['Content-Type'] == content_type
                assert "script-src 'self'" in headers['Content-Security-Policy']
                assert headers['X-Content-Type-Options'] == 'nosniff'
            for path in ('/core/', '/core/../app.js', '/core/%2e%2e/app.js', '/core/unknown.js', '/models.json', '/assets-manifest.json', '/frontend/src/app.ts'):
                assert request(path)[0] == 404, path
            assert request('/api/v1/nodes')[0] == 401
        finally:
            server.shutdown()
            thread.join()
