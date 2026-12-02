"""Create a deterministic source ZIP and integrity receipt, without installing anything."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import stat
import zipfile
import tomllib
import unicodedata

ROOT=Path(__file__).resolve().parents[1]
TOP_FILES = {
    'agentic.py', 'pyproject.toml', 'uv.lock', 'README.md', 'SECURITY.md',
    'LICENSE', 'CONTRIBUTING.md', 'CHANGELOG.md', '.gitignore', '.gitattributes',
}
TOP_DIRS = {'.github', 'src', 'frontend', 'docs', 'examples', 'tests', 'benchmarks', 'tools'}
SKIP = {
    '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache', '.venv', 'venv',
    'node_modules', 'dist', 'build', 'test-results', 'playwright-report', '.git',
    '.pipeline', '.agentic-runtime', 'output', 'input', '.idea', '.vscode',
    '.cache', 'htmlcov',
}
ALLOWED = {'.py', '.md', '.txt', '.json', '.jsonl', '.toml', '.lock', '.yaml',
           '.yml', '.html', '.css', '.ts', '.js', '.mjs', '.svg', '.png', '.csv'}
DENY = {'models.json', 'storage.json', 'credentials.json', 'secrets.json',
        'config.local.json', 'service-account.json', 'service_account.json',
        'id_rsa', 'id_ed25519', '.netrc', '.npmrc', '.pypirc', 'token.json'}
MANIFEST = 'RELEASE-MANIFEST.json'
MAX_FILES = 10000
MAX_BYTES = 256 * 1024**2
WINDOWS_RESERVED = {'con', 'prn', 'aux', 'nul', 'conin$', 'conout$'} | {
    prefix + n for prefix in ('com', 'lpt') for n in '123456789¹²³'
}


def portable_name(name):
    """Reject names that could be reinterpreted by common archive extractors."""
    from pathlib import PurePosixPath
    p = PurePosixPath(name)
    if (not p.parts or p.as_posix() != name or p.is_absolute() or '..' in p.parts
            or any(c in name for c in '\\:<>|?*"') or any(ord(c) < 32 for c in name)
            or any(part.endswith((' ', '.')) or part.split('.')[0].casefold() in WINDOWS_RESERVED
                   for part in p.parts)):
        raise ValueError('Unsafe archive entry: ' + repr(name))
    return p


def validate_names(names):
    # Check every prefix, not only complete names: Foo/a and foo/b collide
    # on case-insensitive filesystems, as do a file and a directory of that name.
    paths = {}
    files = set()
    directories = set()
    for name in names:
        parts = portable_name(name).parts
        for depth in range(1, len(parts) + 1):
            prefix = '/'.join(parts[:depth])
            key = unicodedata.normalize('NFC', prefix).casefold()
            if paths.setdefault(key, prefix) != prefix:
                raise ValueError('Case-insensitive archive path collision')
            if depth == len(parts):
                if key in files or key in directories:
                    raise ValueError('Duplicate entry or file/directory collision')
                files.add(key)
            else:
                if key in files:
                    raise ValueError('File/directory collision')
                directories.add(key)


def source_files(root):
    """Walk only source trees; do not traverse ignored local directories."""
    import os
    root = Path(root)
    selected = []
    for current, dirs, filenames in os.walk(root, topdown=True, followlinks=False):
        folder = Path(current)
        dirs[:] = sorted(d for d in dirs if d.casefold() not in SKIP
                         and (folder != root or d in TOP_DIRS)
                         and (not d.startswith('.') or (folder == root and d == '.github')))
        for d in dirs:
            path = folder / d
            if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
                raise ValueError(f'Link rejected: {path.relative_to(root)}')
        for name in sorted(filenames):
            path = folder / name
            rel = path.relative_to(root)
            if folder == root and name not in TOP_FILES:
                continue
            if name.casefold() in DENY or name.casefold().startswith('.env'):
                raise ValueError(f'Private configuration rejected: {rel}')
            if name.startswith('.') and name not in TOP_FILES:
                continue
            if folder != root and path.suffix.lower() not in ALLOWED:
                continue
            if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
                raise ValueError(f'Link rejected: {rel}')
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError(f'Non-regular or multiply linked source rejected: {rel}')
            selected.append((rel, path, info.st_size))
    if len(selected) + 1 > MAX_FILES or sum(size for _, _, size in selected) > MAX_BYTES:
        raise ValueError('Source exceeds packaging budget')
    validate_names([rel.as_posix() for rel, _, _ in selected] + [MANIFEST])
    for rel, path, _ in sorted(selected, key=lambda item: item[0].as_posix()):
        yield rel, path


def verified_commit(root, files):
    """Only identify a commit when the exact packaged bytes match its tree."""
    import subprocess
    def git(*args):
        return subprocess.check_output(['git','-C',str(root),*args],stderr=subprocess.DEVNULL,timeout=20)
    try:
        if Path(git('rev-parse','--show-toplevel').decode().strip()).resolve()!=root:
            return None
        commit=git('rev-parse','HEAD').decode().strip()
        algorithm=git('rev-parse','--show-object-format').decode().strip()
        if algorithm not in ('sha1','sha256'): return None
        tree={}
        for item in git('ls-tree','-r','-z',commit).split(b'\0'):
            if not item: continue
            meta,name=item.split(b'\t',1)
            mode,kind,oid=meta.decode().split()
            if kind!='blob' or mode not in ('100644','100755'): return None
            tree[name.decode('utf-8')]=oid
        if set(tree)!=set(files): return None
        for name,data in files.items():
            header=('blob '+str(len(data))+'\0').encode()
            if hashlib.new(algorithm,header+data,usedforsecurity=False).hexdigest()!=tree[name]: return None
        return commit
    except (OSError,ValueError,UnicodeError,subprocess.SubprocessError):
        return None


def build(root, destination, source_commit=None):
    root=root.resolve();destination=destination.resolve()
    if destination.is_relative_to(root): raise ValueError('Release destination must be outside checkout')
    if destination.exists(): raise FileExistsError(destination)
    version=tomllib.loads((root/'pyproject.toml').read_text())['project']['version']
    files={rel.as_posix():path.read_bytes() for rel,path in source_files(root)}
    commit=verified_commit(root,files)
    if source_commit is not None and source_commit!=commit:
        raise ValueError('Source commit does not match the packaged Git tree')
    manifest={'schema_version':1,'version':version,'source_commit':commit,
              'files':{name:hashlib.sha256(data).hexdigest() for name,data in files.items()},
              'note':'Integrity only. Authenticity requires a trusted checksum or signature.'}
    files[MANIFEST]=(json.dumps(manifest,sort_keys=True,indent=2)+'\n').encode()
    if sum(map(len, files.values())) > MAX_BYTES: raise ValueError('Archive exceeds packaging budget')
    destination.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(destination,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
        for name,data in sorted(files.items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));info.create_system=3;info.external_attr=(stat.S_IFREG|0o644)<<16
            archive.writestr(info,data,compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
    return hashlib.sha256(destination.read_bytes()).hexdigest()


def verify(path):
    with zipfile.ZipFile(path) as archive:
        entries=archive.infolist();names=[i.filename for i in entries]
        if MANIFEST not in names:
            raise ValueError('Missing manifest')
        if len(names) > MAX_FILES or sum(i.file_size for i in entries) > MAX_BYTES:
            raise ValueError('Archive exceeds verification budget')
        validate_names(names)
        for i in entries:
            if i.orig_filename != i.filename or not stat.S_ISREG(i.external_attr >> 16):
                raise ValueError('Unsafe archive entry type')
        manifest=json.loads(archive.read(MANIFEST)); expected=manifest['files']
        if manifest.get('schema_version') != 1 or not isinstance(expected, dict): raise ValueError('Invalid manifest')
        if set(names)!=(set(expected)|{MANIFEST}) or MANIFEST in expected: raise ValueError('Archive inventory mismatch')
        for name,digest in expected.items():
            if hashlib.sha256(archive.read(name)).hexdigest()!=digest: raise ValueError('Hash mismatch: '+name)
        return {'version':manifest['version'],'files':len(expected),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'verified':True}


def main():
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('path',type=Path);parser.add_argument('--verify',action='store_true');parser.add_argument('--source-commit',help='Assert exact source commit (auto-detected from matching Git tree)'); args=parser.parse_args()
    if args.verify: print(json.dumps(verify(args.path),indent=2));return 0
    digest=build(ROOT,args.path,args.source_commit);result=verify(args.path)
    checksum=args.path.with_name(args.path.name+'.sha256')
    with checksum.open('x',encoding='ascii') as stream:stream.write(f'{digest}  {args.path.name}\n')
    print(json.dumps(result,indent=2));return 0

if __name__=='__main__': raise SystemExit(main())
