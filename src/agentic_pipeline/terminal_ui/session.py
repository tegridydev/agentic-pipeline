"""Session responsibilities for the interactive terminal."""
from __future__ import annotations
from contextlib import contextmanager
import sqlite3
from ..contracts import PipelineError
from .workflow_menu import WorkflowMenu
from .model_menu import ModelMenu
from .operations_menu import OperationsMenu

class Session(WorkflowMenu, ModelMenu, OperationsMenu):
    def __init__(self, root, ui, report, *, development=False):
        self.root = root
        self.ui = ui
        self.report = report
        self.development = development
        self.manager = None
        self.blocked = False

    def close(self):
        if self.manager is not None:
            self.manager.close()
            self.manager = None

    def command(self, *args):
        from ..cli import main
        flags = ['--root', str(self.root)]
        if self.development:
            flags.append('--allow-outdated-runtime')
        try:
            result = main([*flags, *args])
        except SystemExit as exc:
            result = exc.code if isinstance(exc.code,int) else 2
        if result == 130:
            self.ui.line('Stopped. Returning to the menu.')
        elif result:
            self.ui.line(f'Command returned status {result}.')
        return result

    @contextmanager
    def engine(self):
        from ..application import models
        from ..engine import Engine
        engine = Engine(self.root, models(self.root))
        try:
            yield engine
        finally:
            engine.close()

    def run(self):
        actions = [('Open Studio in your browser', self.studio), ('Create a quick workflow', self.quick),
                   ('Saved workflows', self.workflows), ('Local AI and models', self.local_ai),
                   ('Automations and schedules', self.automations), ('Results and execution history', self.results),
                   ('System, security and workspace', self.system)]
        # Previously approved installation is restarted only on explicit menu action;
        # Studio retains its own automatic restart preference.
        while not self.blocked:
            self.ui.line(f'Workspace: {self.root}')
            if self.manager is not None:
                self.ui.line('Managed AI: ' + self.manager.status()['phase'])
            choice = self.ui.choose('Agentic Pipeline  |  Main menu', actions, back='Exit')
            if choice is None:
                self.ui.line('Workspace saved. Goodbye.')
                return 0
            try:
                choice()
            except KeyboardInterrupt:
                self.ui.line('Action interrupted. Returning to the main menu.')
            except (PipelineError, OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
                self.ui.line('Could not complete action: ' + (str(exc) if isinstance(exc, PipelineError) else type(exc).__name__))
        return 3

    def studio(self):
        mode = self.ui.choose('Open Studio', [('Open browser automatically', 'browser'), ('Print local URL only', 'url')])
        if mode is None:
            return
        port = None
        if mode == 'url':
            port = int(self.ui.ask('Local port (use 0 for automatic)', '8765'))
            if not 0 <= port <= 65535:
                raise PipelineError('Port must be between 0 and 65535')
        # Studio owns its own runtime and worker. Avoid two competing managers.
        if self.manager is not None and (self.manager.status()['running'] or self.manager.status()['busy']):
            if not self.ui.yes('Stop the terminal managed AI so Studio can own it'):
                return
        self.close()
        self.ui.line('Studio stays active here. Press Ctrl+C to close it. Active jobs finish before returning to the menu.')
        self.command('gui', *(['--no-browser', '--port', str(port)] if mode == 'url' else []))
