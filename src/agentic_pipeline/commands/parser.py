"""Command-line argument definitions; no workspace or engine initialisation."""
import argparse
from pathlib import Path

def build_parser():
    parser = argparse.ArgumentParser(prog='agentic.py', description='Agentic Pipeline | interactive launcher or scriptable commands')
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--allow-outdated-runtime', action='store_true', help='Development only: explicitly accept an outdated or unverified native runtime')
    sub = parser.add_subparsers(dest='cmd')
    from .. import __version__
    parser.add_argument('--version', action='version', version='Agentic Pipeline ' + __version__)
    parser.add_argument('--quiet', action='store_true', help='Suppress progress events, retain JSON results')

    gui = sub.add_parser('gui', help='Launch local TypeScript Studio')
    gui.add_argument('--port', type=int, default=0)
    gui.add_argument('--no-browser', action='store_true')

    sub.add_parser('init')

    setup = sub.add_parser('setup', help='Check and initialise local workspace')
    setup.add_argument('--discover', action='store_true', help='Probe fixed loopback model endpoints')
    setup.add_argument('--connect', nargs=2, metavar=('SERVICE', 'MODEL'), help='Configure a discovered local model explicitly')
    setup.add_argument('--connection-name', default='local-primary')

    diagnostic = sub.add_parser('doctor', help='Read-only system diagnostics (JSON)')
    diagnostic.add_argument('--json', action='store_true', help='Explicit JSON output; also the default')

    sub.add_parser('security-check', help='Check dated upstream security floors')

    au = sub.add_parser('audit')
    au.add_argument('--online', action='store_true', help='Send installed package names and versions to OSV')
    au.add_argument('--snapshot', help='Workspace-relative OSV JSON list')

    sub.add_parser('sbom')

    sub.add_parser('local-test')

    sub.add_parser('builder')

    sub.add_parser('agents')

    pre = sub.add_parser('preflight', help='System, source and dependency checks')
    pre.add_argument('--online', action='store_true', help='Query public registries and send installed package names and versions to OSV')

    rt = sub.add_parser('runtime-setup', help='Prepare or install a verified isolated Python runtime')
    rt.add_argument('--plan', action='store_true', help='Show the approved download without installing')
    rt.add_argument('--approve-download', action='store_true', help='Explicitly approve the pinned runtime download')

    ai = sub.add_parser('local-ai', help='Hardware, local runtime presets and model setup')
    ai.add_argument('action', choices=['catalogue', 'discover', 'probe', 'pull', 'lm-inventory', 'lm-load', 'lm-unload', 'benchmark'])
    ai.add_argument('name', nargs='?')
    ai.add_argument('--runtime', default='ollama')
    ai.add_argument('--url')
    ai.add_argument('--key-env', default='')
    ai.add_argument('--mode', choices=['json', 'tool', 'embedding'], default='json')
    ai.add_argument('--digest')
    ai.add_argument('--approve-download', action='store_true')
    ai.add_argument('--context', type=int, default=8192)
    ai.add_argument('--limit', type=int, default=320)

    managed = sub.add_parser('managed-ai', help='Install and serve a workspace-owned local AI runtime')
    managed.add_argument('action', choices=['install', 'serve'])
    managed.add_argument('model', nargs='?', default='granite4.2:3b')

    auto = sub.add_parser('automations')
    auto.add_argument('action', choices=['list', 'attempts', 'add', 'enable', 'disable', 'delete', 'tick', 'worker'])
    auto.add_argument('name', nargs='?')
    auto.add_argument('--pipeline')
    auto.add_argument('--mode', choices=['interval', 'folder', 'modified', 'daily', 'weekly'], default='interval')
    auto.add_argument('--minutes', type=int, default=15)
    auto.add_argument('--folder', default='input')
    auto.add_argument('--pattern', default='*')
    auto.add_argument('--input', default='input')
    auto.add_argument('--at', default='09:00')
    auto.add_argument('--days', type=int, nargs='+', default=[0])

    mem = sub.add_parser('memory')
    mem.add_argument('action', choices=['list', 'set', 'delete', 'search', 'prune'])
    mem.add_argument('scope')
    mem.add_argument('key', nargs='?')
    mem.add_argument('value', nargs='?')
    mem.add_argument('--query', default='')
    mem.add_argument('--age', type=int)

    cache = sub.add_parser('cache')
    cache.add_argument('action', choices=['list', 'clear', 'prune'])
    cache.add_argument('--age', type=int)
    cache.add_argument('--bytes', type=int)

    v = sub.add_parser('validate')
    v.add_argument('path')

    r = sub.add_parser('run')
    r.add_argument('path')
    r.add_argument('--dry-run', action='store_true')
    r.add_argument('--approve', action='store_true')

    m = sub.add_parser('models')
    m.add_argument('action', choices=['list', 'test', 'set'])
    m.add_argument('name', nargs='?')
    m.add_argument('--config')
    m.add_argument('--replace', action='store_true')
    m.add_argument('--infer', action='store_true', help='Run a synthetic inference probe, not just discovery')

    h = sub.add_parser('runs')
    h.add_argument('action', choices=['list', 'inspect', 'resume', 'pause', 'cancel', 'manifest', 'dead-letters', 'export-dead-letters', 'interrupted', 'events'])
    h.add_argument('id', nargs='?')
    h.add_argument('--approve', action='store_true')
    h.add_argument('--status')
    h.add_argument('--pipeline')
    h.add_argument('--destination')
    h.add_argument('--node')
    h.add_argument('--limit', type=int)
    h.add_argument('--offset', type=int, default=0)
    h.add_argument('--after', type=int, default=0)

    a = sub.add_parser('artifacts')
    a.add_argument('action', choices=['list', 'lineage', 'preview', 'orphans'])
    a.add_argument('digest', nargs='?')
    a.add_argument('--limit', type=int, default=20)

    storage = sub.add_parser('storage', help='Advisory storage inventory and offline orphan reclamation')
    storage.add_argument('action', choices=['report', 'reclaim', 'retire-checkpoints', 'reclaim-temporary'])
    storage.add_argument('--min-age', type=int, default=86400)
    storage.add_argument('--limit', type=int, default=100)
    storage.add_argument('--warn-bytes', type=int)
    storage.add_argument('--apply', action='store_true')
    storage.add_argument('--offline-confirm', action='store_true')

    backup = sub.add_parser('workspace', help='Offline workspace backup and restore')
    backup.add_argument('action', choices=['backup', 'restore'])
    backup.add_argument('destination', type=Path)
    backup.add_argument('--offline-confirm', action='store_true', help='Confirm all other writers are stopped and source is trusted')
    return parser
