"""Explicit, workspace-owned Ollama provisioning. No shell, global install or auto-update.

The release pins are a dated review, not a promise of vulnerability-free binaries.
The workspace and local OS user are trusted. A local server is not a sandbox.
"""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from dataclasses import asdict, replace
import hashlib
import os
from pathlib import Path
import platform
from .validation_primitives import hex_digest
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request
import urllib.parse
import urllib.error
import zipfile

from . import __version__
from .backends import atomic_json
from .contracts import ConfigError, Denied, PipelineError, parse_json, canonical
from .local_ai import CATALOGUE, capability_probe, hardware, local_config
from .providers import OllamaNative, NoRedirect
from .security import private_directory, safe_path
from .editing import save_model

VERSION = '0.40.19'
RELEASE = 'https://github.com/ollama/ollama/releases/tag/v' + VERSION
BASE = 'https://github.com/ollama/ollama/releases/download/v' + VERSION + '/'
# Source: official expanded release assets, reviewed 2026-12-02.
ASSETS = {
    ('Darwin', 'arm64'): ('ollama-darwin.tgz', 'c335802128e9ac33fc0599fa9da661c3d44fbe0dc0176bb6a2f4134386205942'),
    ('Darwin', 'amd64'): ('ollama-darwin.tgz', 'c335802128e9ac33fc0599fa9da661c3d44fbe0dc0176bb6a2f4134386205942'),
    ('Linux', 'amd64'): ('ollama-linux-amd64.tar.zst', '8eb99f9dd91c82f4c51a2c891415bfbdf07bd43f627d82514c47dfd613d2070f'),
    ('Linux', 'arm64'): ('ollama-linux-arm64.tar.zst', '29e1dd8826628d73c49655b497c70cb3f3c40f7d0d43ca8f8a150a4e6e4dbc72'),
    ('Windows', 'amd64'): ('ollama-windows-amd64.zip', '0114b9f103d783b96f14390cf7f11d0fa360040b3ee9941f370fdee503cca308'),
    ('Windows', 'arm64'): ('ollama-windows-arm64.zip', '8f082879da3dca04b04941f4a1f949a1f5ac760bd4ee94461bae42947492c491'),
}
GIB = 1024 ** 3
MAX_ARCHIVE = 4 * GIB
MAX_EXPANDED = 12 * GIB
MAX_MODEL = 32 * GIB
PORT = 11435
URL = f'http://127.0.0.1:{PORT}'
def connection_name(tag, digest):
    return 'managed-' + tag.replace(':', '-') + '-' + digest[:8]
CHUNK = 1024 * 1024
DOWNLOAD_HOSTS = {'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}


def _policy():
    from .runtime_security import report
    if not report()['meets_reviewed_floors']:
        raise Denied('Managed installation and launch require a security-policy-compliant Python runtime')


def platform_asset():
    arch = {'x86_64': 'amd64', 'amd64': 'amd64', 'aarch64': 'arm64', 'arm64': 'arm64'}.get(platform.machine().lower())
    asset = ASSETS.get((platform.system(), arch))
    if not asset:
        raise ConfigError('No reviewed portable runtime for this platform')
    if asset[0].endswith('.zst') and sys.version_info < (3, 14):
        raise ConfigError('Managed Linux installation requires Python 3.14+ with standard-library Zstandard support; existing runtime connections still work')
    if asset[0].endswith('.zst'):
        try:
            from compression import zstd  # noqa: F401
        except ImportError:
            raise ConfigError('This Python build lacks standard-library Zstandard support') from None
    return asset


def _check_url(url, hosts):
    u = urllib.parse.urlsplit(url)
    if u.scheme != 'https' or u.hostname not in hosts or u.port not in (None, 443) or u.username or u.password or u.fragment:
        raise Denied('Unapproved download destination')


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check_url(newurl, DOWNLOAD_HOSTS)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url, *, registry=False):
    _check_url(url, {'registry.ollama.ai'} if registry else DOWNLOAD_HOSTS)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect() if registry else _Redirect())
    req = urllib.request.Request(url, headers={'User-Agent': f'AgenticPipeline/{__version__}', 'Accept-Encoding': 'identity', 'Accept': 'application/vnd.docker.distribution.manifest.v2+json' if registry else 'application/octet-stream'})
    try:
        return opener.open(req, timeout=30)
    except (OSError, urllib.error.URLError):
        raise PipelineError('Approved download source unreachable; check network access and retry') from None


def manifest(tag):
    """Resolve only a bundled catalogue tag; hash exact registry manifest bytes.

    TLS/registry trust is not publisher signature verification. Never accept remote
    model pointers or follow manifest-controlled URLs in this process.
    """
    if tag not in {r[0] for r in CATALOGUE}:
        raise Denied('Select a model from the curated catalogue')
    family, variant = tag.split(':')
    with _open(f'https://registry.ollama.ai/v2/library/{family}/manifests/{variant}', registry=True) as response:
        raw = response.read(1024 * 1024 + 1)
        header = response.headers.get('Docker-Content-Digest')
    if len(raw) > 1024 * 1024:
        raise ConfigError('Model manifest exceeds limit')
    digest = hashlib.sha256(raw).hexdigest()
    if header and header != 'sha256:' + digest:
        raise Denied('Registry manifest digest mismatch')
    doc = parse_json(raw.decode('utf-8'))
    if not isinstance(doc, dict) or doc.get('schemaVersion') != 2 or not isinstance(doc.get('layers'), list) or not 1 <= len(doc['layers']) <= 128:
        raise ConfigError('Unsupported model manifest')
    layers = [doc.get('config'), *doc['layers']]
    size = 0
    for layer in layers:
        if not isinstance(layer, dict) or not isinstance(layer.get('digest'), str) or not (layer['digest'].startswith('sha256:') and hex_digest(layer['digest'][7:])) or type(layer.get('size')) is not int or not 0 <= layer['size'] <= MAX_MODEL or layer.get('urls'):
            raise Denied('Unsupported model layer')
        size += layer['size']
    if not any(l.get('mediaType') == 'application/vnd.ollama.image.model' and l['size'] > 0 for l in doc['layers']) or not 0 < size <= MAX_MODEL:
        raise Denied('Manifest does not describe bounded local model weights')
    return digest, size


def _sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def _cancel(event):
    if event.is_set():
        raise PipelineError('Setup cancelled')


def _download(asset, digest, target, event, progress):
    # Target is a fresh private staging directory, never an existing executable.
    _cancel(event)
    count = 0
    h = hashlib.sha256()
    deadline = time.monotonic() + 3600
    with _open(BASE + asset) as response, target.open('xb') as out:
        raw_total = response.headers.get('Content-Length')
        total = int(raw_total) if raw_total and raw_total.isdecimal() else None
        if total is not None and not 0 < total <= MAX_ARCHIVE:
            raise Denied('Runtime archive exceeds size limit')
        while True:
            _cancel(event)
            if time.monotonic() > deadline:
                raise PipelineError('Runtime download deadline exceeded')
            chunk = response.read(CHUNK)
            if not chunk:
                break
            count += len(chunk)
            if count > MAX_ARCHIVE:
                raise Denied('Runtime archive exceeds size limit')
            h.update(chunk)
            out.write(chunk)
            progress('Downloading runtime', count, total)
        out.flush()
        os.fsync(out.fileno())
    if not count or (total is not None and count != total) or h.hexdigest() != digest:
        raise Denied('Runtime archive SHA-256 or length mismatch')


def extract(archive, destination, event):
    """Extract regular files only, with size/count/path bounds and no metadata restore."""
    total = 0
    count = 0
    seen = set()
    files = {}
    def add(name, size, directory, executable, source):
        nonlocal total, count
        _cancel(event)
        count += 1
        if count > 20000 or type(size) is not int or size < 0:
            raise Denied('Archive entry limit exceeded')
        name = name.removeprefix('./').rstrip('/')
        if name in ('', '.') and directory:
            return
        if len(name) > 512 or any(part in ('', '.', '..') for part in name.split('/')):
            raise Denied('Unsafe archive member')
        # safe_path also rejects reserved Windows names and credential paths.
        path = safe_path(destination, name)
        key = name.casefold()
        if key in seen:
            raise Denied('Duplicate or case-colliding archive member')
        seen.add(key)
        if directory:
            path.mkdir(parents=True, exist_ok=True)
            return
        total += size
        if total > MAX_EXPANDED or shutil.disk_usage(destination).free < size:
            raise Denied('Archive expansion or disk limit exceeded')
        path.parent.mkdir(parents=True, exist_ok=True)
        written = 0
        h = hashlib.sha256()
        with source() as inp, path.open('xb') as out:
            while True:
                _cancel(event)
                b = inp.read(CHUNK)
                if not b:
                    break
                written += len(b)
                if written > size:
                    raise Denied('Archive member exceeds declared size')
                h.update(b)
                out.write(b)
        if written != size:
            raise Denied('Incomplete archive member')
        if os.name == 'posix':
            path.chmod(0o700 if executable or path.name == 'ollama' else 0o600)
        files[name] = h.hexdigest()
    if archive.name.endswith('.zip'):
        with zipfile.ZipFile(archive) as z:
            for member in z.infolist():
                mode = member.external_attr >> 16
                kind = stat.S_IFMT(mode)
                if member.flag_bits & 1 or kind not in (0, stat.S_IFREG, stat.S_IFDIR) or (kind == stat.S_IFDIR and not member.is_dir()):
                    raise Denied('Archive links, special or encrypted entries forbidden')
                add(member.filename, member.file_size, member.is_dir(), bool(mode & 0o111), lambda: z.open(member))
    else:
        mode = 'r|zst' if archive.name.endswith('.zst') else 'r|gz'
        with tarfile.open(archive, mode) as tar:
            for member in tar:
                if not (member.isfile() or member.isdir()) or member.issparse():
                    raise Denied('Archive links, sparse or special entries forbidden')
                add(member.name, member.size, member.isdir(), bool(member.mode & 0o111), lambda: tar.extractfile(member))
    return files


@contextmanager
def ownership(home):
    path = home / 'owner.lock'
    if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
        raise Denied('Unsafe managed runtime lock')
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0), 0o600)
    with os.fdopen(fd, 'r+b') as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise Denied('Unsafe managed runtime lock')
        if st.st_size == 0:
            f.write(b'0'); f.flush()
        f.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise ConfigError('Another workspace manager owns the local runtime') from None
        yield


def _read_json(path, limit=4 * 1024 * 1024):
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size > limit:
        raise Denied('Unsafe managed runtime receipt')
    return parse_json(path.read_text(encoding='utf-8'))


class Manager:
    """One setup job/owned child per Studio. No background daemon after normal exit."""
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.home = self.root / '.pipeline' / 'managed-ai'
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        self.thread = None
        self.process = None
        self.owner = None
        self.plan_data = None
        self.closed = False
        self.state = {'phase': 'Idle', 'completed': 0, 'total': None, 'error': None}

    def _dirs(self):
        private_directory(self.root / '.pipeline')
        private_directory(self.home)
        for sub in ('runtimes', 'models', 'runtime-home'):
            private_directory(self.home / sub)

    def _progress(self, phase, completed=0, total=None):
        with self.lock:
            self.state.update(phase=phase, completed=completed, total=total, error=None)

    def status(self):
        with self.lock:
            busy = bool(self.thread and self.thread.is_alive())
            running = bool(self.process and self.process.poll() is None)
            result = {**self.state, 'busy': busy, 'running': running, 'installed': (self.home / 'active.json').is_file(), 'runtime_version': VERSION, 'release': RELEASE}
            if result['phase'] == 'Ready' and not running:
                result['phase'] = 'Runtime stopped'
            try:
                platform_asset()
                result['platform_supported'] = True
            except PipelineError as exc:
                result.update(platform_supported=False, platform_note=str(exc))
            return result

    def plan(self, tag):
        _policy()
        with self.lock:
            if self.closed or self.status()['busy'] or self.status()['running']:
                raise ConfigError('Stop the managed runtime before preparing a new setup')
            self.plan_data = None
            asset, digest = platform_asset()
            info = hardware(self.root)
            row = next((r for r in CATALOGUE if r[0] == tag), None)
            if row is None:
                raise ConfigError('Select a catalogue model')
            if info['ram_bytes'] is None or info['ram_bytes'] < (row[2] - .5) * GIB:
                raise ConfigError('Insufficient or unknown system memory for this model profile')
            pin, size = manifest(tag)
            # Conservative allowance for runtime archive, expanded files, weights and OS headroom.
            if info.get('available_ram_bytes') is not None and info['available_ram_bytes'] < size * 1.25 + GIB:
                raise ConfigError('Insufficient currently available RAM; close other applications or choose a smaller model')
            required = size + 8 * GIB
            if info['workspace_free_bytes'] is None or info['workspace_free_bytes'] < required:
                raise ConfigError('Insufficient free workspace disk for the model and runtime')
            self.plan_data = {'id': secrets.token_hex(16), 'expires': time.monotonic() + 900, 'asset': asset, 'runtime_digest': digest, 'runtime_version': VERSION, 'tag': tag, 'model_digest': pin, 'model_bytes': size, 'connection': connection_name(tag, pin), 'required_free_bytes': required, 'licence': row[4], 'source': row[7], 'runtime_source': RELEASE}
            return {k: v for k, v in self.plan_data.items() if k != 'expires'}

    def _claim(self):
        with self.lock:
            _cancel(self.cancel)
            self._dirs()
            self.owner = ownership(self.home)
            try:
                self.owner.__enter__()
            except BaseException:
                self.owner = None
                raise

    def _stop_child(self, *, release=True):
        with self.lock:
            p, self.process = self.process, None
            try:
                if p and p.poll() is None:
                    try:
                        if os.name == 'posix': os.killpg(p.pid, signal.SIGTERM)
                        else: p.terminate()
                        p.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        if os.name == 'posix': os.killpg(p.pid, signal.SIGKILL)
                        else: p.kill()
                        p.wait(timeout=5)
                    except ProcessLookupError:
                        p.wait(timeout=5)
            finally:
                if release and self.owner:
                    self.owner.__exit__(None, None, None)
                    self.owner = None

    def _receipt(self, asset, digest):
        directory = self.home / 'runtimes' / digest
        if not directory.is_dir():
            raise ConfigError('Managed runtime files missing; prepare a new installation')
        private_directory(directory)
        receipt = _read_json(directory / 'receipt.json')
        if receipt.get('asset') != asset or receipt.get('digest') != digest or not isinstance(receipt.get('files'), dict):
            raise Denied('Managed runtime receipt mismatch')
        payload = directory / 'payload'
        if payload.is_symlink() or not payload.is_dir():
            raise Denied('Unsafe runtime payload')
        expected = receipt['files']
        actual = set()
        for base, dirs, files in os.walk(payload, followlinks=False):
            for n in dirs:
                d = Path(base) / n
                if d.is_symlink() or getattr(d, 'is_junction', lambda: False)():
                    raise Denied('Unsafe runtime directory')
            for n in files:
                _cancel(self.cancel)
                path = Path(base) / n
                rel = path.relative_to(payload).as_posix()
                actual.add(rel)
                checked = safe_path(payload, rel)
                if rel not in expected or _sha(checked) != expected[rel]:
                    raise Denied('Managed runtime file integrity mismatch')
        if actual != set(expected):
            raise Denied('Managed runtime file missing')
        candidates = ('ollama.exe', 'bin/ollama.exe') if os.name == 'nt' else ('bin/ollama', 'ollama', 'Ollama.app/Contents/Resources/ollama')
        exe = next((payload / n for n in candidates if n in expected), None)
        if not exe:
            raise ConfigError('Runtime archive does not contain the expected CLI executable')
        return exe

    def _install(self, plan):
        asset, digest = plan['asset'], plan['runtime_digest']
        dest = self.home / 'runtimes' / digest
        if not dest.exists():
            with tempfile.TemporaryDirectory(prefix='install-', dir=self.home) as td:
                stage = Path(td)
                archive = stage / asset
                _download(asset, digest, archive, self.cancel, self._progress)
                self._progress('Verifying and extracting runtime')
                install = stage / 'install'
                install.mkdir(mode=0o700)
                payload = install / 'payload'
                payload.mkdir(mode=0o700)
                files = extract(archive, payload, self.cancel)
                atomic_json(install / 'receipt.json', {'asset': asset, 'digest': digest, 'files': files})
                _cancel(self.cancel)
                install.rename(dest)
        self._progress('Checking installed runtime integrity')
        return self._receipt(asset, digest)

    def _launch(self, exe):
        _cancel(self.cancel)
        # Never attach to, replace, or stop an unrelated local server.
        with socket.socket() as sock:
            # POSIX permits rebinding after our previous server's TIME_WAIT sockets.
            if os.name == 'posix': sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try: sock.bind(('127.0.0.1', PORT))
            except OSError: raise ConfigError(f'Port {PORT} is in use; stop the other service manually') from None
        home = str(self.home / 'runtime-home')
        keys = ('PATH', 'SystemRoot', 'WINDIR', 'SYSTEMDRIVE', 'COMSPEC', 'TEMP', 'TMP', 'TMPDIR', 'LANG', 'LC_ALL')
        env = {k: os.environ[k] for k in keys if k in os.environ}
        env.update(HOME=home, USERPROFILE=home, APPDATA=home, LOCALAPPDATA=home, XDG_CONFIG_HOME=home, XDG_CACHE_HOME=home,
                   OLLAMA_HOST=f'127.0.0.1:{PORT}', OLLAMA_MODELS=str(self.home / 'models'), OLLAMA_NO_CLOUD='1', OLLAMA_NUM_PARALLEL='1', OLLAMA_MAX_LOADED_MODELS='1', OLLAMA_CONTEXT_LENGTH='8192', OLLAMA_NOPRUNE='1')
        with self.lock:
            _cancel(self.cancel)
            self.process = subprocess.Popen([str(exe), 'serve'], cwd=exe.parent, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, shell=False, start_new_session=os.name == 'posix')
        provider = OllamaNative(local_config('ollama', 'discovery', url=URL), timeout=2)
        deadline = time.monotonic() + 90
        self._progress('Starting local runtime')
        while time.monotonic() < deadline:
            _cancel(self.cancel)
            if not self.process or self.process.poll() is not None:
                raise PipelineError('Managed runtime exited during startup; check OS and driver compatibility')
            try:
                result = provider._request('/api/version')
            except PipelineError:
                self.cancel.wait(.25)
                continue
            if not isinstance(result, dict) or result.get('version') != VERSION or not self.process or self.process.poll() is not None:
                raise Denied('Local runtime version or process mismatch')
            return
        raise PipelineError('Managed runtime readiness timed out')

    def _pull(self, plan, model):
        provider = OllamaNative(model, timeout=5)
        try:
            asyncio.run(provider.verify_local())
            return
        except Denied:
            pass
        # Re-resolve before the pull to detect tag drift. Ollama ultimately owns
        # blob retrieval; post-pull digest verification is mandatory before inference.
        _cancel(self.cancel)
        if manifest(plan['tag'])[0] != plan['model_digest']:
            raise Denied('Model tag changed since approval; prepare a new setup plan')
        _cancel(self.cancel)
        req = urllib.request.Request(URL + '/api/pull', data=canonical({'model': plan['tag'], 'stream': True}).encode(), headers={'Content-Type': 'application/json'})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        deadline = time.monotonic() + 7200
        total_response = 0
        success = False
        with opener.open(req, timeout=30) as response:
            while True:
                _cancel(self.cancel)
                if time.monotonic() > deadline or not self.process or self.process.poll() is not None:
                    raise PipelineError('Model download interrupted or timed out')
                line = response.readline(65537)
                if not line:
                    break
                total_response += len(line)
                if len(line) > 65536 or total_response > 64 * 1024 * 1024:
                    raise Denied('Model progress response exceeds bounds')
                row = parse_json(line.decode('utf-8'))
                if not isinstance(row, dict) or row.get('error'):
                    raise PipelineError('Runtime reported model download failure')
                if row.get('status') == 'success':
                    success = True
                    break
                done, total = row.get('completed'), row.get('total')
                if type(done) is int and type(total) is int and 0 <= done <= total <= MAX_MODEL:
                    self._progress('Downloading model layer', done, total)
                else:
                    self._progress('Preparing model download')
                if shutil.disk_usage(self.home).free < GIB:
                    raise PipelineError('Free disk reserve exhausted during model download')
        if not success:
            raise PipelineError('Model download did not report completion')
        asyncio.run(provider.verify_local())

    def _configure(self, plan, *, download):
        row = next(r for r in CATALOGUE if r[0] == plan['tag'])
        embed = row[3] == 'Embeddings'
        model = local_config('ollama', plan['tag'], url=URL, structured=not embed, tools=False, embeddings=embed, context_tokens=8192, thinking=False if plan['tag'].startswith('granite4.2:') else None, temperature=row[5], top_p=row[6], expected_digest=plan['model_digest'], require_local_model=True, timeout_seconds=120)
        if download:
            self._pull(plan, model)
        self._progress('Checking model digest')
        asyncio.run(OllamaNative(model, timeout=5).verify_local())
        _cancel(self.cancel)
        self._progress('Testing synthetic inference')
        if not asyncio.run(capability_probe(model, 'embedding' if embed else 'json'))['passed']:
            raise PipelineError('Model failed its required synthetic capability probe; connection not activated')
        _cancel(self.cancel)
        # A capability test never executes a real tool or grants workflow permissions.
        name = connection_name(plan['tag'], plan['model_digest'])
        from .application import models
        current = models(self.root).get(name)
        if current is None and not embed:
            self._progress('Testing synthetic tool calling')
            try:
                capable = asyncio.run(capability_probe(replace(model, tools=True), 'tool'))['passed']
            except PipelineError:
                capable = False
            model = replace(model, tools=capable)
        elif current is not None:
            # Preserve the existing tested capability and reject edited/conflicting profiles.
            model = replace(model, tools=current.get('tools', False))
        _cancel(self.cancel)
        with self.lock:
            _cancel(self.cancel)
            if current is not None and current != asdict(model):
                raise ConfigError(f'Connection {name} already exists with different settings; no overwrite performed')
            if current is None:
                save_model(self.root, name, asdict(model))
            atomic_json(self.home / 'active.json', {k: plan[k] for k in ('asset', 'runtime_digest', 'runtime_version', 'tag', 'model_digest')})
            self.state['connection'] = name
            self.state['tools_verified'] = model.tools
            self._progress('Ready')

    def _job(self, plan, download):
        try:
            self._claim()
            if download and shutil.disk_usage(self.home).free < plan['required_free_bytes']:
                raise ConfigError('Free disk changed since approval; choose a smaller model or free space')
            exe = self._install(plan) if download else self._receipt(plan['asset'], plan['runtime_digest'])
            self._launch(exe)
            self._configure(plan, download=download)
        except Exception as exc:
            self._stop_child()
            with self.lock:
                self.state.update(phase='Cancelled' if self.cancel.is_set() else 'Failed', error=str(exc)[:240] if isinstance(exc, PipelineError) else type(exc).__name__, completed=0, total=None)

    def start(self, *, plan_id=None, approved=False, restart=False):
        _policy()
        with self.lock:
            if self.closed or self.status()['busy'] or self.status()['running']:
                raise ConfigError('A managed runtime or setup job is already active')
            if self.owner:
                self._stop_child()
            if restart:
                self._dirs()
                plan = _read_json(self.home / 'active.json')
                asset, digest = platform_asset()
                if plan.get('asset') != asset or plan.get('runtime_digest') != digest or plan.get('runtime_version') != VERSION or plan.get('tag') not in {r[0] for r in CATALOGUE} or not isinstance(plan.get('model_digest'), str) or not hex_digest(plan['model_digest']):
                    raise Denied('Saved installation is not compatible with the reviewed runtime pin')
            else:
                plan = self.plan_data
                if approved is not True or not plan or plan_id != plan['id'] or time.monotonic() > plan['expires']:
                    raise Denied('Prepare a current plan and explicitly approve installation')
                self.plan_data = None
            self.cancel.clear()
            self._progress('Preparing workspace')
            self.thread = threading.Thread(target=self._job, args=(plan, not restart), daemon=True)
            self.thread.start()
            return {'accepted': True}

    def stop(self):
        with self.lock:
            self.cancel.set()
            busy = bool(self.thread and self.thread.is_alive())
            if not busy or self.state['phase']=='Ready':
                self._stop_child()
                self._progress('Stopped')
            else:
                self._stop_child(release=False)
                self._progress('Cancelling')
        return self.status()

    def close(self):
        with self.lock:
            self.closed = True
            self.cancel.set()
        # Stop the child immediately to unblock pending inference/download calls.
        # Job observes cancellation before activation; it cleans its staging directory.
        self._stop_child(release=not (self.thread and self.thread.is_alive()) or self.state['phase']=='Ready')
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=5)
        if not (self.thread and self.thread.is_alive()):
            self._stop_child()
