"""Stable scriptable entry point; implementations live in commands/."""
from __future__ import annotations
import sqlite3
import sys
from .application import models, definition, doctor
from .contracts import PipelineError
from .commands.output import dump
from .commands.parser import build_parser
from .commands.runtime_gate import check_runtime


def main(argv=None):
    args = build_parser().parse_args(argv)
    root = args.root.resolve()
    try:
        blocked = check_runtime(root, args, argv)
        if blocked is not None:
            return blocked
        return dispatch(root, args)
    except (KeyboardInterrupt, EOFError):
        return 130
    except (PipelineError, OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
        from .terminal import display
        print('Error: ' + display(str(exc) if isinstance(exc, PipelineError) else type(exc).__name__), file=sys.stderr)
        return 2


def dispatch(root, args):
    from .commands import system, automation, models as model_runtime
    standalone = {
        None: system.interactive, 'gui': system.gui,
        'storage': system.storage, 'automations': automation.automations,
        'local-test': model_runtime.local_test, 'agents': model_runtime.agents,
        'doctor': system.diagnostics, 'sbom': system.sbom, 'audit': system.audit,
        'workspace': system.workspace, 'managed-ai': model_runtime.managed_ai,
        'local-ai': model_runtime.local_ai, 'init': system.setup, 'setup': system.setup,
    }
    if args.cmd in standalone:
        return standalone[args.cmd](root, args)

    from .commands import execution, state, model_commands
    from .engine import Engine
    handlers = {
        'builder': execution.builder, 'memory': state.memory, 'cache': state.cache,
        'validate': execution.workflow, 'run': execution.workflow,
        'models': model_commands.configured_models, 'runs': execution.runs,
        'artifacts': execution.artifacts,
    }
    e = Engine(root, models(root))
    try:
        return handlers[args.cmd](root, args, e)
    finally:
        e.close()
