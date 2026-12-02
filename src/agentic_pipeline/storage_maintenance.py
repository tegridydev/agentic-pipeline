"""Advisory storage inventory and explicit offline orphan reclamation.

The caller must stop all workspace users before applying a plan. The journal
write lock fences normal run creation, but is not an OS-wide filesystem lock.
"""
from __future__ import annotations
import hashlib
import os
from .validation_primitives import hex_digest
import shutil
import stat
import time
from .contracts import PipelineError, integer, parse_json
from .backends import settings



def references(store):
    """Reject malformed references rather than guessing which blobs are live."""
    refs = set()
    def add(value):
        if not isinstance(value, str) or not hex_digest(value):
            raise PipelineError('Invalid journal artifact reference; maintenance refused')
        refs.add(value)
    for table in ('nodes', 'cache', 'batches'):
        for row in store.db.execute(f'SELECT artifact FROM {table} WHERE artifact IS NOT NULL'):
            descriptor = parse_json(row[0])
            if not isinstance(descriptor, dict) or 'digest' not in descriptor:
                raise PipelineError('Malformed artifact descriptor; maintenance refused')
            add(descriptor['digest'])
    for row in store.db.execute('SELECT sources FROM nodes'):
        sources = parse_json(row[0])
        if not isinstance(sources, list):
            raise PipelineError('Invalid lineage references; maintenance refused')
        for value in sources:
            add(value)
    return refs


def _safe_stat(path):
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or getattr(path, 'is_junction', lambda: False)():
        return None
    if os.name == 'posix' and st.st_uid != os.geteuid():
        return None
    return st


def _identity(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _inventory(store, min_age, limit, now):
    refs = references(store)
    found = set()
    counts = {k: {'files': 0, 'bytes': 0} for k in ('referenced', 'orphan', 'partial', 'other', 'unsafe')}
    eligible = []
    eligible_count = eligible_bytes = 0
    for path in sorted(store.blobs.iterdir(), key=lambda p: p.name):
        st = _safe_stat(path)
        if st is None:
            counts['unsafe']['files'] += 1
            continue
        if hex_digest(path.name):
            found.add(path.name)
            kind = 'referenced' if path.name in refs else 'orphan'
        else:
            kind = 'partial' if path.name.startswith('.partial-') else 'other'
        counts[kind]['files'] += 1
        counts[kind]['bytes'] += st.st_size
        if kind == 'orphan' and now - st.st_mtime >= min_age:
            eligible_count += 1
            eligible_bytes += st.st_size
            if len(eligible) < limit:
                eligible.append((path, st))
    missing = refs - found
    journal_bytes = 0
    for suffix in ('', '-wal', '-shm', '-journal'):
        path = store.home / ('runs.sqlite' + suffix)
        if path.exists():
            st = _safe_stat(path)
            if st is None:
                raise PipelineError('Unsafe journal file')
            journal_bytes += st.st_size
    report = {'advisory_only': True, 'blob_storage': counts,
              'blob_bytes': sum(v['bytes'] for v in counts.values()),
              'journal_bytes': journal_bytes, 'free_disk_bytes': shutil.disk_usage(store.home).free,
              'missing_reference_count': len(missing), 'missing_references': sorted(missing)[:limit],
              'minimum_age_seconds': min_age, 'eligible_count': eligible_count,
              'eligible_bytes': eligible_bytes,
              'candidates': [{'digest': p.name, 'bytes': s.st_size} for p, s in eligible],
              'candidate_limit': limit, 'cache_backend': settings(store.root)['cache']}
    return report, eligible


def storage_report(store, *, min_age=86400, limit=100, warn_bytes=None):
    integer(min_age, 'orphan age', 86400, 10**10)
    integer(limit, 'candidate limit', 1, 1000)
    if warn_bytes is not None:
        integer(warn_bytes, 'storage warning bytes', 0, 2**50)
    report, _ = _inventory(store, min_age, limit, time.time())
    report['warning_threshold_bytes'] = warn_bytes
    report['warning_threshold_exceeded'] = (report['blob_bytes'] + report['journal_bytes'] > warn_bytes) if warn_bytes is not None else None
    return report


def reclaim(store, *, min_age=86400, limit=100, apply=False, offline_confirm=False):
    """Remove a bounded batch of old, hash-valid unreferenced blobs only.

    Explicit offline confirmation is mandatory; no partial, unsafe, unknown,
    corrupt or referenced file is removed. Never call this on a live workspace.
    """
    integer(min_age, 'orphan age', 86400, 10**10)
    integer(limit, 'candidate limit', 1, 1000)
    if not apply:
        return {**storage_report(store, min_age=min_age, limit=limit), 'removed_count': 0, 'removed_bytes': 0}
    if not offline_confirm:
        raise PipelineError('Stop all workspace users, back up, and explicitly confirm offline maintenance')
    if store.db.in_transaction:
        raise PipelineError('Maintenance requires a dedicated journal connection')
    store.db.execute('BEGIN IMMEDIATE')
    try:
        if store.db.execute("SELECT 1 FROM runs WHERE status IN ('pending','running') LIMIT 1").fetchone():
            raise PipelineError('Resolve pending or running executions before reclaiming storage')
        report, eligible = _inventory(store, min_age, limit, time.time())
        if report['cache_backend'] not in ('sqlite', 'disabled'):
            raise PipelineError('Orphan reclamation requires SQLite or disabled cache; external/RAM cache inventory is incomplete')
        if report['missing_reference_count'] or report['blob_storage']['unsafe']['files']:
            raise PipelineError('Missing references or unsafe blob entries; maintenance refused')
        # Validate every candidate before unlinking any. Use descriptor checks
        # to reject substituted files and never follow a symlink.
        for path, before in eligible:
            fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0))
            with os.fdopen(fd, 'rb') as stream:
                actual = os.fstat(stream.fileno())
                if _identity(actual) != _identity(before) or not stat.S_ISREG(actual.st_mode) or actual.st_nlink != 1:
                    raise PipelineError('Artifact changed during maintenance')
                if hashlib.file_digest(stream, 'sha256').hexdigest() != path.name:
                    raise PipelineError('Corrupt orphan candidate; maintenance refused')
                if _identity(os.fstat(stream.fileno())) != _identity(before):
                    raise PipelineError('Artifact changed during maintenance')
        removed_count = removed_bytes = 0
        for path, before in eligible:
            current = _safe_stat(path)
            if current is None or _identity(current) != _identity(before):
                raise PipelineError('Artifact changed during maintenance; inspect workspace')
            path.unlink()
            removed_count += 1
            removed_bytes += before.st_size
        return {**report, 'advisory_only': False, 'removed_count': removed_count, 'removed_bytes': removed_bytes,
                'note': 'Pre-cleanup inventory. Only unreferenced blobs removed; journal history unchanged.'}
    finally:
        # No journal mutations are made. Filesystem deletion is not transactional.
        store.db.rollback()


def retire_checkpoints(store, *, min_age=86400, limit=100, apply=False, offline_confirm=False):
    """Retire verified batch references of old, successfully completed runs.

    No files are removed here. Normal orphan reclamation is a separate action.
    The final artifact, node lineage, events and dead letters are retained.
    """
    from .storage import Artifact
    integer(min_age, 'checkpoint age', 86400, 10**10)
    integer(limit, 'node limit', 1, 1000)
    if apply and not offline_confirm:
        raise PipelineError('Stop all workspace users, back up, and explicitly confirm offline maintenance')
    if store.db.in_transaction:
        raise PipelineError('Maintenance requires a dedicated journal connection')
    store.db.execute('BEGIN IMMEDIATE' if apply else 'BEGIN')
    try:
        if apply and store.db.execute("SELECT 1 FROM runs WHERE status IN ('pending','running') LIMIT 1").fetchone():
            raise PipelineError('Resolve pending or running executions before retiring checkpoints')
        report,_=_inventory(store,min_age,limit,time.time())
        if report['cache_backend'] not in ('sqlite','disabled'):
            raise PipelineError('Checkpoint retirement requires complete cache inventory')
        if report['missing_reference_count'] or report['blob_storage']['unsafe']['files']:
            raise PipelineError('Missing references or unsafe blob entries; maintenance refused')
        rows=store.db.execute("""SELECT n.run,n.id,n.artifact FROM nodes n JOIN runs r ON r.id=n.run
            WHERE r.status='completed' AND r.ended<=? AND n.status='completed' AND n.artifact IS NOT NULL
            AND EXISTS(SELECT 1 FROM batches b WHERE b.run=n.run AND b.node=n.id)
            ORDER BY r.ended,n.run,n.id LIMIT ?""",(time.time()-min_age,limit)).fetchall()
        plans=[]; retired_refs={}
        for row in rows:
            final=Artifact(**parse_json(row['artifact'])); store.verify(final)
            h=hashlib.sha256(); total=count=parts=offset=0
            for b in store.db.execute('SELECT ordinal,offset,artifact FROM batches WHERE run=? AND node=? ORDER BY ordinal',(row['run'],row['id'])):
                if b['ordinal']!=parts or b['offset']<=offset:
                    raise PipelineError('Invalid batch checkpoint')
                a=Artifact(**parse_json(b['artifact'])); ph=hashlib.sha256(); size=lines=0; last=b''
                with store.open_blob(a) as stream:
                    while chunk:=stream.read(262144):
                        size+=len(chunk); lines+=chunk.count(b'\n'); last=chunk[-1:]; ph.update(chunk); h.update(chunk)
                store.check_blob(a,ph.hexdigest(),size,lines)
                if size and last!=b'\n': raise PipelineError('Invalid batch framing')
                total+=size; count+=lines; parts+=1; offset=b['offset']
                retired_refs[a.digest]=retired_refs.get(a.digest,0)+1
            store.check_blob(final,h.hexdigest(),total,count)
            plans.append({'run':row['run'],'node':row['id'],'checkpoints':parts,'logical_checkpoint_bytes':total})
        # Estimate unique newly unreferenced bytes, excluding every other
        # journal reference (including shared batches, cache and lineage).
        kept=set()
        for table in ('nodes','cache'):
            for row in store.db.execute(f'SELECT artifact FROM {table} WHERE artifact IS NOT NULL'):
                kept.add(parse_json(row[0])['digest'])
        for row in store.db.execute('SELECT sources FROM nodes'):
            kept.update(parse_json(row[0]))
        for row in store.db.execute('SELECT artifact FROM batches'):
            digest=parse_json(row[0])['digest']
            if digest in retired_refs: retired_refs[digest]-=1
        orphan_bytes=sum(store.path(d).stat().st_size for d,n in retired_refs.items() if n==0 and d not in kept)
        if apply:
            for plan in plans:
                store.db.execute('DELETE FROM batches WHERE run=? AND node=?',(plan['run'],plan['node']))
                from .contracts import canonical
                store.db.execute('INSERT INTO events(run,node,event,at,detail) VALUES(?,?,?,?,?)',
                    (plan['run'],plan['node'],'node.checkpoints_retired',time.time(),canonical({'checkpoints':plan['checkpoints']})))
            store.db.commit()
        return {'advisory_only':not apply,'nodes':plans,'retired_nodes':len(plans) if apply else 0,
                'potential_orphan_bytes':orphan_bytes,'removed_bytes':0,
                'note':'Final artifacts and events retained. Separate offline reclaim is required to remove eligible orphan files.'}
    finally:
        if store.db.in_transaction: store.db.rollback()


def reclaim_temporary(store, *, min_age=86400, limit=100, apply=False, offline_confirm=False):
    """Explicit offline reclamation of old engine-owned temporary files only.

    Old anonymous SQLite temp files cannot be attributed safely and are excluded.
    Never touch output files or arbitrary paths outside private state.
    """
    integer(min_age,'temporary age',86400,10**10)
    integer(limit,'candidate limit',1,1000)
    if apply and not offline_confirm:
        raise PipelineError('Explicit offline confirmation required')
    if store.db.in_transaction:
        raise PipelineError('Maintenance requires a dedicated journal connection')
    store.db.execute('BEGIN IMMEDIATE' if apply else 'BEGIN')
    try:
        if apply and store.db.execute("SELECT 1 FROM runs WHERE status IN ('pending','running') LIMIT 1").fetchone():
            raise PipelineError('Resolve pending or running executions before temporary reclamation')
        now=time.time()
        candidates=[]
        for folder,prefix in ((store.blobs,'.partial-'),(store.home,'.dedup-')):
            for path in sorted(folder.iterdir()):
                if not path.name.startswith(prefix): continue
                st=_safe_stat(path)
                if st is None: raise PipelineError('Unsafe temporary entry; maintenance refused')
                if now-st.st_mtime>=min_age and len(candidates)<limit:
                    candidates.append((path,st))
        removed=0
        for path,before in candidates:
            current=_safe_stat(path)
            if current is None or _identity(current)!=_identity(before):
                raise PipelineError('Temporary entry changed; maintenance refused')
        if apply:
            for path,before in candidates:
                current = _safe_stat(path)
                if current is None or _identity(current)!=_identity(before):
                    raise PipelineError('Temporary entry changed; maintenance refused')
                path.unlink(); removed+=before.st_size
            from .durability import sync_directory
            for folder in {path.parent for path,_ in candidates}: sync_directory(folder)
        return {'advisory_only':not apply,'candidates':[{'path':path.relative_to(store.home).as_posix(),'bytes':st.st_size} for path,st in candidates], 'removed_count':len(candidates) if apply else 0,'removed_bytes':removed}
    finally:
        store.db.rollback()
