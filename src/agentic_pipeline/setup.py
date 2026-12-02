"""Offline-first, repeatable workspace setup and explicit local model discovery."""
from __future__ import annotations
from .durability import publish_new
import asyncio
import os
import platform
import shutil
import sqlite3
import sys
import tempfile
from importlib.util import find_spec
from contextlib import closing
from pathlib import Path
from .contracts import ConfigError, PipelineError, canonical, load_json, ident
from .security import safe_path
from .backends import DEFAULT, settings


def available(module: str) -> bool:
    try:
        return find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def model_config(root: Path) -> dict:
    from .providers import Model
    path = safe_path(root, 'models.json')
    raw = load_json(path) if path.exists() else {}
    if not isinstance(raw, dict):
        raise ConfigError('models.json must contain an object')
    for name, config in raw.items():
        ident(name)
        Model.parse(config)
    return raw


def sqlite_capability_report() -> dict:
    """Exercise journal capabilities and retain a useful failure reason."""
    try:
        from .security import defensive_sqlite
        with closing(sqlite3.connect(':memory:')) as db:
            defensive_sqlite(db)
            db.execute('CREATE TABLE probe(value TEXT)')
            db.execute("CREATE INDEX probe_index ON probe(json_extract(value, '$.id'))")
            db.execute('INSERT INTO probe VALUES (?)', ('{"id":1}',))
            ok = db.execute("SELECT json_extract(value, '$.id') FROM probe").fetchone() == (1,)
            return {'passed': ok, 'detail': 'Defensive configuration and JSON index passed' if ok else 'JSON index returned an unexpected result'}
    except (AttributeError, sqlite3.Error, ValueError) as exc:
        return {'passed': False, 'detail': f'{type(exc).__name__}: {exc}'}


def sqlite_capability() -> bool:
    return sqlite_capability_report()['passed']


def health(root: Path) -> dict:
    """No external connections, installation or modification of workspace files."""
    root = Path(root).resolve()
    checks = []
    def check(name, ok, detail, optional=False):
        checks.append({'name': name, 'status': 'pass' if ok else 'optional' if optional else 'fail', 'detail': detail})
    check('Python', (3,12) <= sys.version_info[:2] < (3,16) and sys.version_info.releaselevel == 'final', platform.python_version())
    capability = sqlite_capability_report()
    check('SQLite', sqlite3.sqlite_version_info >= (3, 37) and capability['passed'], sqlite3.sqlite_version + '; ' + capability['detail'])
    with closing(sqlite3.connect(':memory:')) as db:
        try:
            db.execute('CREATE VIRTUAL TABLE probe USING fts5(value)')
            fts = True
        except sqlite3.OperationalError:
            fts = False
    check('Full-text search', fts, 'FTS5 available' if fts else 'Native lexical retrieval remains available', True)
    assets = Path(__file__).with_name('web')
    from .asset_integrity import REQUIRED
    check('Studio assets', all((assets / f).is_file() and (assets / f).stat().st_size > 0 for f in REQUIRED), 'Bundled frontend; Node.js not required')
    # A local receipt detects accidental bundled asset changes, not malicious
    # changes to both the assets and receipt. It is not a compiler attestation.
    from .asset_integrity import check_assets
    asset_report = check_assets(assets)
    check('Studio asset integrity', asset_report['passed'], asset_report['detail'])
    try:
        for folder in ('input','output','pipelines'):
            p = safe_path(root, folder)
            if p.exists() and not p.is_dir(): raise ConfigError('Expected workspace directory: '+folder)
        state=root/'.pipeline'
        for path in (state,state/'blobs'):
            if path.is_symlink() or getattr(path,'is_junction',lambda:False)() or (path.exists() and not path.is_dir()): raise ConfigError('Unsafe state directory')
        check('Workspace paths', True, 'Local workspace directories')
    except (OSError, PipelineError):
        check('Workspace paths', False, 'Unsafe or conflicting workspace directory')
    try:
        config = settings(root)
        check('Storage configuration', config['retrieval'] != 'fts5' or fts, ' / '.join(config.values()))
        for kind, module in (('postgresql','psycopg'),('redis','redis'),('valkey','redis')):
            if kind in config.values(): check(kind+' driver', available(module), 'Selected backend driver; service connectivity not tested', True)
    except (OSError, ValueError, PipelineError):
        check('Storage configuration', False, 'Invalid storage.json; existing configuration retained')
    try:
        configured = model_config(root)
        check('Model configuration', True, f'{len(configured)} configured model(s); offline classifier included')
        missing = sum(bool(c.get('key_env') and not os.getenv(c['key_env'])) for c in configured.values())
        check('Model credentials', not missing, f'{missing} configured credential reference(s) missing', True)
    except (OSError, ValueError, PipelineError, TypeError):
        check('Model configuration', False, 'Invalid models.json; existing configuration retained')
    try:
        parent = root
        while not parent.exists() and parent != parent.parent: parent = parent.parent
        free = shutil.disk_usage(parent).free
        check('Free disk space', free >= 64*1024**2, f'{free//1024**2:,} MiB free', True)
    except OSError:
        check('Free disk space', False, 'Could not measure disk space', True)
    from .runtime_security import report as runtime_report
    runtime = runtime_report()
    for component in runtime['checks']:
        checks.append({'name':'Security: '+component['name'],'status':'pass' if component['status']=='meets_reviewed_floor' else 'warning','detail':component['current']+'; '+component['required']})
    try:
        os_release=platform.freedesktop_os_release() if platform.system()=='Linux' else {}
    except OSError:
        os_release={}
    return {'os_release':{key:os_release[key] for key in ('ID','VERSION_ID','PRETTY_NAME') if key in os_release},'security_runtime':runtime,'ready': not any(c['status']=='fail' for c in checks), 'platform':platform.system(), 'architecture':platform.machine(), 'python':platform.python_version(), 'sqlite':sqlite3.sqlite_version, 'workspace':str(root), 'uv':bool(shutil.which('uv')), 'local_runtime_commands':{'ollama':bool(shutil.which('ollama')), 'llama-server':bool(shutil.which('llama-server'))}, 'checks':checks, 'optional_drivers':{m:available(m) for m in ('psycopg','redis')}, 'security_audit':'Offline configuration checks only; no live advisory or OS audit performed.'}


def create_json_once(path: Path, value: dict) -> bool:
    """Atomic no-clobber publication; retain an existing user configuration."""
    if path.exists(): return False
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix='.setup-')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            f.write(canonical(value)+'\n'); f.flush(); os.fsync(f.fileno())
        try: publish_new(temp, path)
        except FileExistsError: return False
        return True
    finally: Path(temp).unlink(missing_ok=True)


def initialise(root: Path) -> dict:
    root = Path(root).resolve()
    report = health(root)
    if not report['ready']:
        failed = ', '.join(c['name'] for c in report['checks'] if c['status']=='fail')
        raise ConfigError('System check failed: '+failed+'; run doctor for details')
    root.mkdir(parents=True, exist_ok=True)
    created = []
    for folder in ('input','output','pipelines'):
        p = safe_path(root, folder)
        if not p.exists():
            p.mkdir(exist_ok=True); created.append(folder+'/')
    # Keep existing workspaces on the existing default retrieval behaviour.
    for filename, data in (('storage.json',DEFAULT),('models.json',{})):
        if create_json_once(safe_path(root, filename),data): created.append(filename)
    from .storage import Store
    store = Store(root, journal_only=True)
    try:
        # Verify real journal access, not merely SQLite import availability.
        with store.db: store.db.execute('SELECT 1 FROM runs LIMIT 1').fetchone()
    finally: store.close()
    return {**report,'created':created,'initialised':True}


LOCAL_ENDPOINTS = {'ollama':('http://127.0.0.1:11434','ollama'), 'lm-studio':('http://127.0.0.1:1234/v1','openai'), 'compatible-8080':('http://127.0.0.1:8080/v1','openai'), 'compatible-8000':('http://127.0.0.1:8000/v1','openai'), 'compatible-30000':('http://127.0.0.1:30000/v1','openai'), 'koboldcpp':('http://127.0.0.1:5001/v1','openai')}


async def discover_local() -> list[dict]:
    """Explicit user action: fixed loopback endpoints only, no prompts or model pulls."""
    from .providers import Model, make_provider, cloud_identifier
    async def probe(name, url, protocol):
        try:
            provider = make_provider(Model(url,'discovery',protocol=protocol),timeout=1.5)
            names = await provider.discover()
            return {'service':name,'status':'available','models':list(dict.fromkeys(n for n in names if 0<len(n)<=256 and not cloud_identifier(n) and all(ord(c)>=32 for c in n)))[:100]}
        except (OSError, PipelineError, ValueError, TypeError):
            return {'service':name,'status':'unavailable','models':[]}
    return await asyncio.gather(*(probe(name,*details) for name,details in LOCAL_ENDPOINTS.items()))


def configure_local(root: Path, service: str, model: str, name: str) -> dict:
    from .editing import save_model
    if service not in LOCAL_ENDPOINTS or not isinstance(model,str): raise ConfigError('Unknown local model service')
    found=asyncio.run(discover_local())
    if not any(row['service']==service and model in row['models'] for row in found): raise ConfigError('Model not discovered; start the local service and retry')
    url, protocol=LOCAL_ENDPOINTS[service]
    save_model(root,name,{'base_url':url,'model':model,'protocol':protocol,'external':False,'structured':False,'tools':False,'require_local_model':protocol=='ollama','context_tokens':8192 if protocol=='ollama' else 0})
    return {'saved':True,'name':name}
