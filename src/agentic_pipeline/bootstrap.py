"""Approved, isolated CPython remediation. The checkout and OS user are trusted.

The release is reviewed and pinned, not automatically replaced by a mutable latest URL.
No package installer, shell, administrator access or system Python modification.
"""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import time

from .contracts import ConfigError, Denied, PipelineError
from .security import private_directory

RELEASE = '20261201'
PYTHON = '3.14.10'
BASE = 'https://github.com/astral-sh/python-build-standalone/releases/download/' + RELEASE + '/'
# Official immutable release expanded assets, reviewed 2026-12-02.
ASSETS = {
    ('Linux', 'x86_64'): ('x86_64-unknown-linux-gnu', 'aba74de36483922c75f15c424def465a0024885e5b01bf53cb56e465329af83c'),
    ('Linux', 'aarch64'): ('aarch64-unknown-linux-gnu', 'f413a2ffa1d4eedac2e2a8bff20a9940fc1a7f8e7710a9519fee6268180de8ec'),
    ('Darwin', 'x86_64'): ('x86_64-apple-darwin', 'a64526ad7a225fc47b48b299f537f9abccbc615709c6fa4eb0c4d97d4543af03'),
    ('Darwin', 'aarch64'): ('aarch64-apple-darwin', 'ade4bddbbe48904b26c1ac6fd2f54e68e6a33c90ff8dc3f2d45e441a8a950937'),
    ('Windows', 'x86_64'): ('x86_64-pc-windows-msvc', 'f47ace812a8d49a9a81e833e1b53c7115bc64d9202c71ac8a72fb20e49a68517'),
    ('Windows', 'aarch64'): ('aarch64-pc-windows-msvc', 'b63d4c635af1555ac9df33d7064a7767e07d79b21d9b1949f7392852617f68a6'),
}
MAX_DOWNLOAD = 150 * 1024**2
MAX_EXPANDED = 1024**3
MAX_FILES = 100_000
MAX_RECEIPT = 32 * 1024**2
CHECKOUT = Path(__file__).resolve().parents[2]


def plan():
    arch = {'amd64':'x86_64', 'x86_64':'x86_64', 'arm64':'aarch64', 'aarch64':'aarch64'}.get(platform.machine().lower())
    system = platform.system()
    asset = ASSETS.get((system, arch))
    if not asset:
        raise ConfigError('No reviewed Python download for this platform; install a supported interpreter manually')
    if system == 'Linux' and platform.libc_ver()[0] != 'glibc':
        raise ConfigError('Managed Python currently requires Linux glibc; use a supported vendor interpreter')
    target, digest = asset
    filename = f'cpython-{PYTHON}+{RELEASE}-{target}-install_only.tar.gz'
    return {'version': PYTHON, 'release': RELEASE, 'platform': system, 'architecture': arch,
            'url': BASE + filename, 'sha256': digest, 'max_download_bytes': MAX_DOWNLOAD,
            'location': '.agentic-runtime/' + digest}


def _environment():
    # Isolated Python ignores PYTHON* variables. Also remove dynamic loader overrides.
    return {k:v for k,v in os.environ.items() if not k.upper().startswith(('PYTHON','LD_','DYLD_'))}


def _executable(directory):
    candidate = directory / 'python' / ('python.exe' if platform.system() == 'Windows' else 'bin/python3')
    if not candidate.is_file() or not candidate.resolve().is_relative_to(directory.resolve()):
        raise Denied('Managed Python executable is missing or escapes its installation')
    return candidate


def _diagnostic(value, limit=500):
    # Never emit raw terminal control sequences from subprocess diagnostics.
    return ''.join(c if c.isprintable() else ' ' for c in str(value))[:limit]


def _probe(executable):
    code = ('import sys,json; sys.path.insert(0,sys.argv[1]); '
            'from agentic_pipeline.runtime_security import report; '
            'from agentic_pipeline.setup import sqlite_capability_report; '
            'r=report(); r["sqlite_details"]=sqlite_capability_report(); '
            'r["sqlite_capability"]=r["sqlite_details"]["passed"]; print(json.dumps(r))')
    try:
        result = subprocess.run([str(executable), '-I', '-B', '-c', code, str(CHECKOUT/'src')],
                                env=_environment(), capture_output=True, text=True, timeout=30, check=True)
    except subprocess.CalledProcessError as exc:
        detail = _diagnostic(exc.stderr or 'No stderr returned')
        raise PipelineError(f'Managed interpreter probe exited {exc.returncode}: {detail}') from None
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        raise PipelineError('Managed interpreter probe failed: '+_diagnostic(exc)) from None
    try:
        data = json.loads(result.stdout)
        if (not isinstance(data, dict) or type(data.get('meets_reviewed_floors')) is not bool
                or type(data.get('sqlite_capability')) is not bool
                or not isinstance(data.get('checks'), list)
                or not isinstance(data.get('sqlite_details'), dict)
                or data['sqlite_details'].get('passed') is not data['sqlite_capability']
                or not isinstance(data['sqlite_details'].get('detail'), str)):
            raise ValueError('Incomplete interpreter report')
        rows = data['checks']
        if (len(rows) != 4 or any(not isinstance(row, dict) or not all(isinstance(row.get(k), str)
                for k in ('name','current','status','required')) for row in rows)
                or {row['name'] for row in rows} != {'CPython','SQLite','Expat','TLS'}):
            raise ValueError('Incomplete native version checks')
    except (ValueError, TypeError) as exc:
        raise PipelineError('Invalid managed interpreter probe report: '+_diagnostic(exc)) from None
    failures = [f"{row['name']}: detected {row['current']}; required {row['required']}"
                for row in rows if row['status'] != 'meets_reviewed_floor']
    if not data['sqlite_capability']:
        failures.append('SQLite capability: '+data['sqlite_details']['detail'])
    if failures or not data['meets_reviewed_floors']:
        detail = '; '.join(_diagnostic(item) for item in failures) or 'Native policy rejected the interpreter'
        raise Denied('Downloaded interpreter failed security or capability checks: '+detail)
    return data


def _download(info, destination):
    from .managed_ai import _open
    digest = hashlib.sha256(); count = 0; start = time.monotonic()
    with _open(info['url']) as response, destination.open('xb') as out:
        size = response.headers.get('Content-Length')
        if size is not None and (not size.isdecimal() or not 0 < int(size) <= MAX_DOWNLOAD):
            raise Denied('Unexpected Python archive size')
        while True:
            if time.monotonic()-start > 600:
                raise Denied('Python download deadline exceeded')
            chunk = response.read(1024**2)
            if not chunk: break
            count += len(chunk)
            if count > MAX_DOWNLOAD: raise Denied('Python archive exceeds download limit')
            digest.update(chunk); out.write(chunk)
        out.flush(); os.fsync(out.fileno())
    if not count or (size is not None and count != int(size)) or digest.hexdigest() != info['sha256']:
        raise Denied('Python archive SHA256 or length mismatch')


def extract_verified(archive, destination, expected_digest):
    # Verify again before opening the parser, including offline supplied archives.
    with archive.open('rb') as raw:
        if os.fstat(raw.fileno()).st_size > MAX_DOWNLOAD or hashlib.file_digest(raw, 'sha256').hexdigest() != expected_digest:
            raise Denied('Python archive SHA256 mismatch')
        raw.seek(0)
        total = 0; count = 0; seen = set()
        with tarfile.open(fileobj=raw, mode='r:gz') as tar:
            for member in tar:
                count += 1; total += member.size
                name = member.name.removeprefix('./').rstrip('/')
                parts = PurePosixPath(name).parts
                if (count > MAX_FILES or not 0 <= member.size <= MAX_EXPANDED or total > MAX_EXPANDED
                    or not parts or parts[0] != 'python' or len(name) > 512
                    or any(p in ('..','.') for p in parts) or '\\' in name or ':' in name
                    or not (member.isfile() or member.isdir() or member.issym() or member.islnk())):
                    raise Denied('Unsafe Python archive entry')
                key = '/'.join(parts)
                if platform.system() == 'Windows': key = key.casefold()
                if key in seen: raise Denied('Duplicate Python archive entry')
                seen.add(key)
                if member.issym() or member.islnk():
                    link = member.linkname
                    if not link or '\\' in link or ':' in link or PurePosixPath(link).is_absolute():
                        raise Denied('Unsafe Python archive link')
                    base = destination / name if member.issym() else destination / 'placeholder'
                    if not (base.parent / link).resolve().is_relative_to((destination/'python').resolve()):
                        raise Denied('Python archive link escapes installation')
                # Standard data filter refuses special files, external links and dangerous modes.
                try:
                    tar.extract(member, path=destination, filter='data')
                except tarfile.TarError as exc:
                    raise Denied('Unsafe Python archive extraction: '+type(exc).__name__) from None


def _file_inventory(directory):
    """Record extracted files and links without following directory symlinks.

    Receipts protect against accidental corruption or unexpected additions, not
    malicious modification by the owner of both files and receipt.
    """
    base=directory/'python'
    if base.is_symlink() or getattr(base,'is_junction',lambda:False)() or not base.is_dir():
        raise Denied('Unsafe managed Python payload')
    entries={}; total=0
    def fail(error): raise error
    for parent, dirs, files in os.walk(base,followlinks=False,onerror=fail):
        for name in [*dirs,*files]:
            path=Path(parent)/name; rel=path.relative_to(directory).as_posix()
            if len(entries)>=MAX_FILES or len(rel)>512: raise Denied('Managed Python inventory exceeds limit')
            mode=path.lstat().st_mode
            if path.is_symlink():
                if name in dirs: dirs.remove(name)
                if not path.resolve().is_relative_to(base.resolve()): raise Denied('Managed Python link escapes payload')
                entries[rel]={'link':os.readlink(path)}
            elif getattr(path,'is_junction',lambda:False)():
                raise Denied('Managed Python junction rejected')
            elif stat.S_ISDIR(mode): entries[rel]={'directory':True}
            elif stat.S_ISREG(mode):
                size=path.stat().st_size; total+=size
                if total>MAX_EXPANDED: raise Denied('Managed Python payload exceeds size limit')
                with path.open('rb') as stream: digest=hashlib.file_digest(stream,'sha256').hexdigest()
                entries[rel]={'sha256':digest,'size':size}
            else: raise Denied('Unexpected managed Python file type')
    return entries


def installed(checkout=CHECKOUT):
    """Reuse only the current approved installation, never an arbitrary PATH entry."""
    try:
        info = plan()
    except ConfigError:
        return None
    home = checkout / '.agentic-runtime'; target = home / info['sha256']
    if home.is_symlink() or getattr(home,'is_junction',lambda:False)(): raise Denied('Unsafe managed Python directory')
    if target.is_symlink() or getattr(target,'is_junction',lambda:False)(): raise Denied('Unsafe managed Python installation')
    if not target.exists(): return None
    private_directory(home); private_directory(target)
    receipt = target/'receipt.json'
    if receipt.is_symlink() or not receipt.is_file() or receipt.stat().st_size > MAX_RECEIPT:
        raise Denied('Managed Python receipt missing or invalid; remove the installation and retry')
    data=json.loads(receipt.read_text(encoding='utf-8'))
    if not isinstance(data,dict) or data.get('plan') != info:
        raise Denied('Managed Python receipt differs from the reviewed release')
    if data.get('files') != _file_inventory(target):
        raise Denied('Managed Python files differ from the verified installation; remove it and retry')
    executable = _executable(target)
    _probe(executable)
    return executable


@contextmanager
def _install_lock(home):
    """Process-owned lock; an interrupted installer cannot leave a stale claim."""
    private_directory(home)
    path = home / 'install.lock'
    if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
        raise Denied('Unsafe runtime install lock')
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0)
                 | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0), 0o600)
    with os.fdopen(fd, 'r+b') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise Denied('Unsafe runtime install lock descriptor')
        if os.name == 'posix': os.fchmod(stream.fileno(), 0o600)
        stream.seek(0, 2)
        if stream.tell() == 0: stream.write(b'0'); stream.flush()
        stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Denied('Another Python installation is in progress; retry after it finishes') from None
        # Closing the descriptor releases the lock even after exceptions.
        yield


def install(*, approved=False, checkout=CHECKOUT):
    if approved is not True: raise Denied('Explicit Python download approval required')
    existing = installed(checkout)
    if existing: return existing
    info = plan(); home = checkout/'.agentic-runtime'
    with _install_lock(home):
        # Recheck under the lock; another process may have published meanwhile.
        existing = installed(checkout)
        if existing: return existing
        if shutil.disk_usage(home).free < MAX_EXPANDED + MAX_DOWNLOAD:
            raise Denied('Insufficient disk space for isolated Python (allow at least 1.2 GiB)')
        target = home/info['sha256']
        # Private staging directory, publish only after verification and a successful probe.
        with tempfile.TemporaryDirectory(prefix='install-', dir=home) as tmp:
            stage = Path(tmp); archive = stage/'python.tar.gz'; payload = stage/'payload'; payload.mkdir(mode=0o700)
            print('Downloading approved Python '+PYTHON+' ...', file=sys.stderr)
            _download(info, archive)
            print('Verifying and extracting Python ...', file=sys.stderr)
            extract_verified(archive, payload, info['sha256'])
            _probe(_executable(payload))
            receipt=json.dumps({'plan':info,'files':_file_inventory(payload)},sort_keys=True,separators=(',',':'))
            if len(receipt.encode('utf-8'))>MAX_RECEIPT: raise Denied('Managed Python receipt exceeds limit')
            (payload/'receipt.json').write_text(receipt, encoding='utf-8')
            if target.exists(): raise Denied('Managed runtime already exists; retry setup')
            payload.rename(target)
        return installed(checkout)


def relaunch(executable, argv):
    return subprocess.call([str(executable), '-I', '-B', str(CHECKOUT/'agentic.py'), *argv], env=_environment())
