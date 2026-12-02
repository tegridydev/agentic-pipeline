"""Workspace boundary. Trusted local configuration; no model-driven paths or URLs."""
from pathlib import Path
from .contracts import Denied
import os, stat
from .validation_primitives import reserved_path_component, signed_number

SENSITIVE={'.venv','venv','node_modules','__pycache__','.pytest_cache','.agentic-runtime','.env','.ssh','.aws','.git','.pipeline','id_rsa','id_ed25519','credentials','secrets','.envrc','.npmrc','.netrc','.pypirc','.git-credentials','.gitconfig','.docker','.kube','.gnupg','.azure','.gcloud','.config','.password-store','credentials.json','secrets.json','service-account.json','.git-credential','.pypi-token','.sops','.vault-token','.terraformrc','terraform.tfstate','terraform.tfstate.backup','.terraform','.dockerconfigjson','auth.json'}
def safe_path(root: Path, value: str, *, write=False) -> Path:
    if not isinstance(value,str) or not value or '\x00' in value: raise Denied('Invalid path')
    if any(ord(c)<32 or ord(c)==127 or 0xD800<=ord(c)<=0xDFFF for c in value) or any(c in value for c in '\\:<>|?*"'): raise Denied('Unsafe or non-portable path characters (including colon and backslash)')
    rel=Path(value)
    if any(part.rstrip(' .')!=part or reserved_path_component(part) for part in rel.parts): raise Denied('Reserved path component')
    if rel.is_absolute() or rel.drive or '..' in rel.parts: raise Denied('Path must be workspace-relative')
    if any(p.lower() in SENSITIVE or p.lower().startswith('.env.') or p.lower().endswith(('.pem','.key','.p12','.pfx','.kdbx','.jks','.keystore','.ppk','.tfstate','.tfvars')) for p in rel.parts): raise Denied('Sensitive path blocked')
    if not rel.parts: raise Denied('File path required')
    if write and rel.parts[0]!='output': raise Denied('Writes restricted to output/')
    current=root.resolve()
    for part in rel.parts:
        current=current / part
        if current.is_symlink() or getattr(current,'is_junction',lambda:False)(): raise Denied('Symlinks and junctions are not permitted')
        if current.exists():
            st=current.stat()
            if not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)): raise Denied('Special files blocked')
            if stat.S_ISREG(st.st_mode) and st.st_nlink>1: raise Denied('Hard-linked files blocked')
    if not current.resolve().is_relative_to(root.resolve()): raise Denied('Path escapes workspace')
    return current

def csv_safe(value):
    if isinstance(value,str):
        import unicodedata
        probe=unicodedata.normalize('NFKC',value)
        start=0
        while start<len(probe) and (probe[start].isspace() or unicodedata.category(probe[start]) in ('Cc','Cf')): start+=1
        probe=probe[start:]
        # Plain signed ASCII numbers and a lone sign are not formulas. Do not
        # exempt strings whose normalised form differs (controls/confusables).
        if value == probe and (signed_number(value) or value in ('-', '+')):
            return value
        if probe.startswith(('=','+','-','@')) or value.startswith(('\t','\r','\n')): return "'"+value
    return value


def open_input(root: Path,path: Path,*,encoding=None,newline=None):
    """Open a regular input without following symlinks on supported POSIX systems.

    The workspace root itself must be trusted. Windows uses a checked fallback;
    SQLite has its own file-opening interface and is not covered by this helper.
    """
    import io
    root=root.resolve(); rel=path.relative_to(root)
    safe_path(root,rel.as_posix())
    flags=os.O_RDONLY|getattr(os,'O_BINARY',0)|getattr(os,'O_NONBLOCK',0)|getattr(os,'O_NOFOLLOW',0)
    if os.open in os.supports_dir_fd and hasattr(os,'O_DIRECTORY') and hasattr(os,'O_NOFOLLOW'):
        parent=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            for part in rel.parts[:-1]:
                child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent)
                os.close(parent); parent=child
            fd=os.open(rel.parts[-1],flags,dir_fd=parent)
        finally: os.close(parent)
    else:
        fd=os.open(path,flags)
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1: raise Denied('Unsafe input file descriptor')
        raw=os.fdopen(fd,'rb'); fd=-1
        return io.TextIOWrapper(raw,encoding=encoding,newline=newline) if encoding else raw
    finally:
        if fd!=-1: os.close(fd)


def private_directory(path: Path) -> None:
    """Private state directory; reject links and unexpected owners."""
    if path.is_symlink() or getattr(path,'is_junction',lambda:False)(): raise Denied('Unsafe state directory')
    path.mkdir(mode=0o700,parents=True,exist_ok=True)
    if not path.is_dir(): raise Denied('Unsafe state directory')
    if os.name=='posix':
        st=path.stat()
        if st.st_uid!=os.geteuid(): raise Denied('State directory must be owned by the current user')
        if stat.S_IMODE(st.st_mode)!=0o700: os.chmod(path,0o700)


def defensive_sqlite(db, *, untrusted=False):
    """Reduce SQLite attack surface; does not replace library updates."""
    import sqlite3
    db.setconfig(sqlite3.SQLITE_DBCONFIG_DEFENSIVE, True)
    db.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_LOAD_EXTENSION, False)
    if untrusted:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        for name in ('SQLITE_DBCONFIG_ENABLE_TRIGGER','SQLITE_DBCONFIG_ENABLE_VIEW'):
            if hasattr(sqlite3,name): db.setconfig(getattr(sqlite3,name),False)
        for name,limit in [('SQLITE_LIMIT_ATTACHED',0),('SQLITE_LIMIT_SQL_LENGTH',100000),('SQLITE_LIMIT_COLUMN',256),('SQLITE_LIMIT_EXPR_DEPTH',64),('SQLITE_LIMIT_COMPOUND_SELECT',8),('SQLITE_LIMIT_LENGTH',8*1024**2)]:
            db.setlimit(getattr(sqlite3,name),limit)
