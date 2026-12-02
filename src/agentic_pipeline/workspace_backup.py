"""Explicit offline workspace snapshots. Restore to a NEW directory only.

Stop all writers first. This is not a live distributed snapshot or executable
runtime backup. The manifest detects corruption, not malicious substitution.
"""
from pathlib import Path
import hashlib, os, shutil, sqlite3, tempfile, re, time, unicodedata
from contextlib import closing
from .contracts import ConfigError, Denied, canonical, parse_json
from .security import safe_path, open_input, defensive_sqlite
from .storage import Store, JOURNAL_SCHEMA

MAX_FILES=100_000
MAX_MANIFEST=32*1024**2
TREES=('input','output','pipelines','.pipeline/blobs','.pipeline/memory-json')
FILES=('models.json','storage.json','.pipeline/runs.sqlite','.pipeline/studio-draft.json','.pipeline/studio-preferences.json')

def allowed(root, name):
    if not isinstance(name,str) or not name or name.startswith('/') or '\\' in name or any(x in ('','.','..') for x in name.split('/')):
        raise Denied('Invalid snapshot path')
    if name not in FILES and not any(name.startswith(t+'/') for t in TREES): raise Denied('Unsupported snapshot path')
    # .pipeline is private, but its explicitly allowed subtrees are safe.
    if name.startswith('.pipeline/'):
        state=root/'.pipeline'
        if state.is_symlink() or getattr(state,'is_junction',lambda:False)(): raise Denied('Unsafe state directory')
        return safe_path(state,name[len('.pipeline/'):])
    return safe_path(root,name)

def copy_file(src, dst, expected=None):
    dst.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    h=hashlib.sha256(); size=0
    with open_input(src.parent,src) as f, dst.open('xb') as out:
        before=os.fstat(f.fileno())
        if expected is not None and before.st_size!=expected['size']: raise Denied('Snapshot file length mismatch')
        if before.st_size>shutil.disk_usage(dst.parent).free: raise Denied('Insufficient disk for snapshot')
        while chunk:=f.read(1024**2):
            size+=len(chunk)
            if size>before.st_size: raise Denied('Source grew during snapshot')
            out.write(chunk); h.update(chunk)
        after=os.fstat(f.fileno())
        if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns) or size!=before.st_size: raise Denied('Source changed during snapshot')
    if os.name=='posix': dst.chmod(0o600)
    return {'sha256':h.hexdigest(),'size':size}

def inventory(root):
    for name in FILES:
        p=allowed(root,name)
        if p.is_file(): yield name
    for tree in TREES:
        base=allowed(root,tree+'/probe').parent
        if not base.exists(): continue
        for folder,dirs,files in os.walk(base,followlinks=False):
            for d in dirs:
                p=Path(folder)/d
                allowed(root,p.relative_to(root).as_posix()+'/probe')
            for f in files:
                name=(Path(folder)/f).relative_to(root).as_posix()
                allowed(root,name)
                yield name

def destination(source,target):
    source=Path(source).resolve(); target=Path(target).absolute()
    if target.exists() or target.is_symlink() or target.resolve().is_relative_to(source) or source.is_relative_to(target.resolve()): raise ConfigError('Choose a new directory outside the source workspace')
    if not target.parent.is_dir(): raise ConfigError('Destination parent must exist')
    return source,target

def verify_snapshot(root, entries):
    # Validate references against the actual copied journal, including checkpoints.
    with closing(sqlite3.connect((root/'.pipeline/runs.sqlite').as_uri()+'?mode=ro',uri=True)) as db:
        defensive_sqlite(db,untrusted=True)
        deadline=time.monotonic()+60
        db.set_progress_handler(lambda: int(time.monotonic()>deadline),10000)
        if db.execute('PRAGMA user_version').fetchone()[0]!=JOURNAL_SCHEMA: raise Denied('Unsupported snapshot journal schema')
        if db.execute('PRAGMA quick_check').fetchone()[0]!='ok': raise Denied('Snapshot journal failed integrity check')
        refs=set()
        for table in ('nodes','cache','batches'):
            for row in db.execute(f'SELECT artifact FROM {table} WHERE artifact IS NOT NULL'):
                refs.add(parse_json(row[0])['digest'])
        for row in db.execute('SELECT sources FROM nodes'): refs.update(parse_json(row[0]))
        for digest in refs:
            if not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest): raise Denied('Invalid snapshot artifact reference')
            name='.pipeline/blobs/'+digest
            if name not in entries or entries[name]['sha256']!=digest: raise Denied('Missing or corrupt referenced artifact')

def backup(root,target):
    root,target=destination(root,target)
    if not (root/'.pipeline/runs.sqlite').is_file(): raise ConfigError('Initialise workspace first')
    with tempfile.TemporaryDirectory(prefix='.pipeline-backup-',dir=target.parent) as td:
        stage=Path(td)/'snapshot'; stage.mkdir(mode=0o700)
        entries={}; store=Store(root,journal_only=True)
        try:
            if store.db.execute("SELECT 1 FROM runs WHERE status='running' LIMIT 1").fetchone(): raise ConfigError('Stop active runs; resolve interrupted runs before backup')
            journal=stage/'.pipeline/runs.sqlite'; journal.parent.mkdir(mode=0o700)
            with closing(sqlite3.connect(journal)) as db: store.db.backup(db)
            if os.name=='posix': journal.chmod(0o600)
            with journal.open('rb') as f: entries['.pipeline/runs.sqlite']={'sha256':hashlib.file_digest(f,'sha256').hexdigest(),'size':journal.stat().st_size}
            for name in inventory(root):
                if name=='.pipeline/runs.sqlite': continue
                if len(entries)>=MAX_FILES: raise Denied('Too many snapshot files')
                entries[name]=copy_file(allowed(root,name),allowed(stage,name))
            verify_snapshot(stage,entries)
        finally: store.close()
        raw=canonical({'version':1,'files':entries}).encode()
        if len(raw)>MAX_MANIFEST: raise Denied('Snapshot manifest too large')
        (stage/'snapshot.json').write_bytes(raw)
        if target.exists() or target.is_symlink(): raise ConfigError('Destination already exists')
        stage.rename(target)
    return {'path':str(target),'files':len(entries),'note':'Local workspace data only; inference runtime, external stores, RAM and credentials outside workspace excluded.'}

def restore(source,target):
    source,target=destination(source,target)
    manifest=safe_path(source,'snapshot.json')
    with open_input(source,manifest) as f: raw=f.read(MAX_MANIFEST+1)
    if len(raw)>MAX_MANIFEST: raise Denied('Snapshot manifest too large')
    obj=parse_json(raw.decode()); entries=obj.get('files') if isinstance(obj,dict) else None
    if not isinstance(obj,dict) or type(obj.get('version')) is not int or obj.get('version')!=1 or not isinstance(entries,dict) or len(entries)>MAX_FILES or '.pipeline/runs.sqlite' not in entries: raise ConfigError('Invalid snapshot manifest')
    # Fail before allocating staging space for a malformed/oversized manifest.
    total=0; seen=set()
    for name,expected in entries.items():
        allowed(source,name)
        key=unicodedata.normalize('NFC',name).casefold()
        if key in seen: raise Denied('Case-colliding snapshot paths')
        seen.add(key)
        if not isinstance(expected,dict) or set(expected)!={'sha256','size'} or not isinstance(expected['sha256'],str) or not re.fullmatch(r'[0-9a-f]{64}',expected['sha256']) or type(expected['size']) is not int or not 0<=expected['size']<=2**63-1: raise Denied('Invalid snapshot file metadata')
        total+=expected['size']
    if any('/'.join(key.split('/')[:i]) in seen for key in seen for i in range(1,len(key.split('/')))): raise Denied('Snapshot file/directory collision')
    if total>shutil.disk_usage(target.parent).free: raise Denied('Insufficient disk for snapshot restoration')
    with tempfile.TemporaryDirectory(prefix='.pipeline-restore-',dir=target.parent) as td:
        stage=Path(td)/'workspace'; stage.mkdir(mode=0o700)
        for name,expected in entries.items():
            if copy_file(allowed(source,name),allowed(stage,name),expected)!=expected: raise Denied('Snapshot file integrity mismatch')
        verify_snapshot(stage,entries)
        for folder in ('input','output','pipelines'): (stage/folder).mkdir(exist_ok=True)
        if target.exists() or target.is_symlink(): raise ConfigError('Destination already exists')
        stage.rename(target)
    return {'path':str(target),'files':len(entries),'note':'Restore complete; review connections before execution.'}
