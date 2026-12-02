"""System command handlers."""

from __future__ import annotations
import asyncio
from ..contracts import PipelineError, load_json
from ..security import safe_path
from ..application import doctor
from .output import dump


def storage(root, args):
    from ..storage import Store
    from ..storage_maintenance import storage_report, reclaim, retire_checkpoints, reclaim_temporary
    if not (root / '.pipeline/runs.sqlite').is_file():
        raise PipelineError('Initialise workspace first')
    if args.action == 'report' and (args.apply or args.offline_confirm):
        raise PipelineError('Apply flags are only for maintenance actions')
    if args.action != 'report' and args.warn_bytes is not None:
        raise PipelineError('Warning threshold is only for report')
    store = Store(root, journal_only=True)
    try:
        if args.action == 'report':
            result = storage_report(store, min_age=args.min_age, limit=args.limit, warn_bytes=args.warn_bytes)
        else:
            action = {'reclaim':reclaim,'retire-checkpoints':retire_checkpoints,'reclaim-temporary':reclaim_temporary}[args.action]
            result = action(store, min_age=args.min_age, limit=args.limit, apply=args.apply, offline_confirm=args.offline_confirm)
        dump(result)
    finally:
        store.close()
    return 0

def gui(root, args):
    from ..web_api import launch
    return launch(root, getattr(args, 'port', 0), not getattr(args, 'no_browser', False))

def interactive(root, args):
    from ..terminal import start
    return start(root, development=args.allow_outdated_runtime)

def diagnostics(root, args):
    report = doctor(root)
    dump(report)
    return 2 if not report['ready'] else 0 if report['security_runtime']['meets_reviewed_floors'] else 3

def sbom(root, args):
    from ..audit import sbom
    dump(sbom())
    return 0

def audit(root, args):
    from ..audit import audit, offline_audit
    if args.snapshot and args.online:
        raise PipelineError('Choose one audit source')
    result = offline_audit(load_json(safe_path(root, args.snapshot), limit=16 * 1024 ** 2)) if args.snapshot else audit(args.online)
    dump(result)
    return 3 if not result['native_runtime_policy']['meets_reviewed_floors'] or result['findings'] or result.get('unresolved') or (args.snapshot and (not result.get('complete'))) or (args.online and result['live_vulnerability_database'] == 'unavailable or incomplete') else 0

def workspace(root, args):
    from ..workspace_backup import backup, restore
    if not args.offline_confirm:
        raise PipelineError('Stop all other workspace writers, trust the snapshot source and use --offline-confirm')
    dump(backup(root, args.destination) if args.action == 'backup' else restore(root, args.destination))
    return 0

def setup(root, args):
    from ..setup import initialise, discover_local, configure_local
    result = initialise(root)
    if getattr(args, 'connect', None):
        result['connection'] = configure_local(root, *args.connect, args.connection_name)
    if getattr(args, 'discover', False):
        result['local_models'] = asyncio.run(discover_local())
    dump(result)
    return 0
