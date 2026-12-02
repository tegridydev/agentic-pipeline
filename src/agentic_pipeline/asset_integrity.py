"""Verify the shipped Studio assets without requiring Node or a network."""
import hashlib
import json
from pathlib import Path

REQUIRED = frozenset((
    'app.js',
    'components/dom.js',
    'components/feedback.js',
    'components/forms.js',
    'core/api.js',
    'core/navigation.js',
    'core/polling.js',
    'core/router.js',
    'core/state.js',
    'core/theme.js',
    'core/types.js',
    'favicon.svg',
    'graph.js',
    'index.html',
    'studio/actions.js',
    'studio/canvas.js',
    'studio/drafts.js',
    'studio/editor.js',
    'studio/inspector.js',
    'studio/library.js',
    'studio/toolbar.js',
    'style.css',
    'views/artifacts.js',
    'views/automations.js',
    'views/connections.js',
    'views/executions.js',
    'views/memory.js',
    'views/overview.js',
    'views/settings.js',
))


def check_assets(assets: Path, manifest: Path | None = None) -> dict:
    if manifest is None: manifest=assets.parents[2]/'frontend'/'assets-manifest.json'
    try:
        if manifest.is_symlink() or manifest.stat().st_size>65536: raise ValueError('Invalid manifest')
        raw=json.loads(manifest.read_text(encoding='utf-8')); files=raw['files']
        if raw['schema_version']!=1 or set(files)!=REQUIRED: raise ValueError('Invalid manifest inventory')
        for name in sorted(REQUIRED):
            path=assets/name
            if any(part.is_symlink() or getattr(part,'is_junction',lambda:False)() for part in (path, *path.parents) if part == assets or assets in part.parents) or not path.is_file() or path.stat().st_size>16*1024**2: raise ValueError('Invalid asset')
            with path.open('rb') as stream: digest=hashlib.file_digest(stream,'sha256').hexdigest()
            if digest!=files[name]: return {'passed':False,'detail':'Bundled asset differs from receipt: '+name}
        return {'passed':True,'detail':'Bundled asset hashes match receipt; compiler provenance not certified'}
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        return {'passed':False,'detail':'Missing or invalid bundled asset receipt; restore a trusted source checkout'}
