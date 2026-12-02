"""Small standard library terminal interface. All work uses existing services.

No alternate execution engine, shell commands, hidden network calls or TUI.
"""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import itertools
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import time
import unicodedata
import uuid

from . import __version__
from .contracts import PipelineError, load_definition, parse_json
from .security import safe_path


def display(value):
    """Do not let filenames, model identifiers or service errors emit terminal controls."""
    return ''.join(c if not unicodedata.category(c).startswith('C') else '?' for c in str(value))


class Console:
    def __init__(self):
        self.colour = (sys.stdout.isatty() and os.environ.get('TERM') not in (None, 'dumb')
                       and 'NO_COLOR' not in os.environ
                       and (os.name != 'nt' or bool(os.environ.get('WT_SESSION'))))
        self.width = max(24, min(64, shutil.get_terminal_size((64, 24)).columns))

    def tone(self, text, colour='36'):
        return f'\033[{colour}m{text}\033[0m' if self.colour else text

    def heading(self, title, subtitle=''):
        print('\n' + self.tone('=' * self.width, '90'))
        print(self.tone(display(title), '1;35'))
        if subtitle:
            print(display(subtitle))
        print(self.tone('=' * self.width, '90'))

    def line(self, message=''):
        print(display(message))

    def status(self, label, state, detail=''):
        colour = '32' if state == 'OK' else '33' if state in ('REVIEW', 'SKIP', 'PARTIAL') else '31'
        print(f'  {self.tone(state.ljust(6), colour)} {display(label)}' + (f'  |  {display(detail)}' if detail else ''))

    def ask(self, label, default=None):
        value = input(display(label) + (f' [{display(default)}]' if default is not None else '') + ': ').strip()
        return value or (default if default is not None else '')

    def yes(self, label):
        return self.ask(label + ' (y/N)').lower() in ('y', 'yes')

    def choose(self, title, options, *, back='Back'):
        """Return the associated value, not a parsed shell command."""
        self.heading(title)
        for index, (label, _) in enumerate(options, 1):
            print(f'  {self.tone(str(index).rjust(2), "36")}  {display(label)}')
        print(f'   0  {back}')
        while True:
            choice = self.ask('Select')
            if choice == '0':
                return None
            if choice.isascii() and choice.isdecimal() and len(choice) <= 5:
                index = int(choice)
                if 1 <= index <= len(options):
                    return options[index - 1][1]
            self.line('Enter a number from the menu, or 0 to go back.')

    def json(self, value):
        print(json.dumps(value, indent=2, ensure_ascii=True))


def runtime_offer(ui, report, plan):
    ui.heading('Agentic Pipeline  |  Runtime setup', f'v{__version__}')
    for item in report['checks']:
        ui.status(item['name'], 'OK' if item['status'] == 'meets_reviewed_floor' else 'REVIEW', item['current'])
    ui.line('Your runtime does not meet the reviewed security policy.')
    ui.line(f"Install isolated Python {plan['version']} ({plan['platform']} / {plan['architecture']}).")
    for key in ('url', 'sha256', 'location'):
        ui.line(f'{key}: {plan[key]}')
    ui.line('No administrator access or changes to system Python. The archive and native libraries will be verified.')
    return ui.yes('Approve this download')


def local_ready(report, *, development=False):
    return (report['system']['ready']
            and (development or report['system']['security_runtime']['meets_reviewed_floors'])
            and all(row['passed'] for row in report['manifests']['checks'])
            and not report['source_heuristics']['findings']
            and not report['advisories']['findings'])


def show_preflight(ui, report, *, online_only=False):
    ui.heading('System and security checks')
    if not online_only:
        for item in report['system']['checks']:
            state = {'pass': 'OK', 'fail': 'FAIL', 'warning': 'REVIEW', 'optional': 'REVIEW'}[item['status']]
            detail = item['detail'].split(';', 1)[0] if item['name'].startswith('Security:') else item['detail']
            ui.status(item['name'], state, detail)
        for item in report['manifests']['checks']:
            ui.status(item['name'], 'OK' if item['passed'] else 'FAIL')
        findings = report['source_heuristics']['findings']
        ui.status('Source patterns', 'FAIL' if findings else 'OK', f"{report['source_heuristics']['files_scanned']} files checked (heuristic only)")
        for finding in findings[:20]:
            ui.line(f"  {finding['file']}:{finding['line']} {finding['pattern']}")
        ui.line(f"  Python package inventory: {len(report['installed_distributions'])} installed distributions")
        ui.line(f"  uv: {report['uv']['current'] or 'not installed'}")
    osv = report['advisories']
    state = ('FAIL' if osv['findings'] else 'SKIP' if not report['online_requested'] else
             'OK' if report['dependency_coverage_complete'] else 'PARTIAL')
    ui.status('Live advisories', state, osv['status'])
    for finding in osv['findings'][:20]:
        ui.line(f"  {finding['name']} {finding['version']}: {finding['id']}")
    if report['online_requested']:
        ui.line('  Advisory coverage: ' + ('complete for inventoried packages' if report['dependency_coverage_complete'] else 'incomplete'))
        for reason in report.get('coverage_reasons',[]):
            ui.line('  Coverage: '+reason)
        for row in report['freshness']:
            ui.line(f"  {row['name']}: {row['current']} / {row.get('latest', 'unknown')} ({row['status']})")
    for warning in report['warnings']:
        ui.line('  Note: ' + warning)
    ui.line('These checks are not a security certification.')


def start(root, *, development=False):
    """Startup is local by default. Live auditing and downloads need consent."""
    from .preflight import preflight
    from .setup import initialise
    ui = Console()
    ui.heading('Agentic Pipeline', f'v{__version__}  |  Local data and AI workflows')
    ui.line('Checking your system, configuration, packages and source ...')
    report = preflight(root)
    show_preflight(ui, report)
    if not local_ready(report, development=development):
        ui.line('Setup blocked. Fix the failed checks above and run agentic.py again.')
        return 3
    if ui.yes('Check live vulnerabilities and latest versions? Sends package names and versions only'):
        ui.line('Querying public advisory and release services ...')
        online = preflight(root, online=True)
        show_preflight(ui, online, online_only=local_ready(online, development=development))
        if not local_ready(online, development=development):
            ui.line('Setup blocked by security or system findings. Review before continuing.')
            return 3
        if not online['dependency_coverage_complete'] and not ui.yes('Online coverage incomplete. Continue with local checks only'):
            return 3
        report = online
    else:
        ui.line('Offline checks only. Live vulnerabilities have not been cleared.')
    setup = initialise(root)
    ui.status('Workspace', 'OK', 'Created ' + ', '.join(setup['created']) if setup['created'] else 'Existing configuration retained')
    if development:
        ui.line('DEVELOPMENT ONLY: outdated runtime override active. Use synthetic data only.')
    session = Session(root, ui, report, development=development)
    try:
        return session.run()
    finally:
        session.close()


class Session:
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
        from .cli import main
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
        from .cli import models
        from .engine import Engine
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
        if mode is None: return
        port = None
        if mode == 'url':
            port = int(self.ui.ask('Local port (use 0 for automatic)', '8765'))
            if not 0 <= port <= 65535: raise PipelineError('Port must be between 0 and 65535')
        # Studio owns its own runtime and worker. Avoid two competing managers.
        if self.manager is not None and (self.manager.status()['running'] or self.manager.status()['busy']):
            if not self.ui.yes('Stop the terminal managed AI so Studio can own it'):
                return
        self.close()
        self.ui.line('Studio stays active here. Press Ctrl+C to close it. Active jobs finish before returning to the menu.')
        self.command('gui', *(['--no-browser', '--port', str(port)] if mode == 'url' else []))

    def files(self, folder, suffixes=None):
        """Bound listings; never follow directory symlinks. Manual paths remain available."""
        base = safe_path(self.root, folder)
        rows = []
        if base.is_dir():
            for path in itertools.islice(base.iterdir(), 1000):
                rel = path.relative_to(self.root).as_posix()
                try:
                    if path.name.startswith('.') or not safe_path(self.root, rel).is_file():
                        continue
                    if suffixes and path.suffix.lower() not in suffixes:
                        continue
                    rows.append(rel)
                except (PipelineError, OSError):
                    continue
        return sorted(rows)[:50]

    def path(self, title, folder, suffixes=None):
        paths = self.files(folder, suffixes)
        sample_folder = 'examples/datasets' if folder == 'input' else 'examples/pipelines' if folder == 'pipelines' else None
        if folder == 'input':
            paths.extend(self.files('input/imported', suffixes))
        if sample_folder is not None:
            paths.extend(self.files(sample_folder, suffixes))
        manual, imported = object(), object()
        options = [(p, p) for p in paths] + [('Enter a workspace relative path', manual)]
        if folder == 'input': options.append(('Import a file from your computer', imported))
        choice = self.ui.choose(title, options)
        if choice is imported:
            from .workflows import import_file
            source = self.ui.ask('File path (blank to cancel)')
            if not source or not self.ui.yes('Copy this file into the workspace'): return None
            # Expand only ~, not shell expressions. The existing import helper enforces size and format limits.
            choice = import_file(self.root, Path(source).expanduser())
            self.ui.line('Imported: ' + choice)
        if choice is manual:
            choice = self.ui.ask('Path') or None
        if choice is not None:
            safe_path(self.root, choice)
        return choice

    def quick(self):
        from .templates import TEMPLATE_NAMES, AI_TEMPLATES, pipeline_template
        from .cli import models
        from .editing import save_definition
        labels = {'clean':'Clean and deduplicate data','profile':'Profile a dataset','classify':'Classify text with built in classifier','hash':'Calculate record hashes','convert':'Convert data format','document-extraction':'Extract document facts','multi-agent-analysis':'Analyse with multiple agents','research-synthesis':'Synthesise supplied evidence','record-enrichment':'Enrich records','local-qa':'Answer questions from local data','generator-reviewer':'Generate and review a report'}
        kind = self.ui.choose('What do you want to achieve?', [(labels[k] + (' (AI)' if k in AI_TEMPLATES else ''), k) for k in TEMPLATE_NAMES] + [('Describe a custom objective (AI)', 'custom')])
        if kind is None: return
        source = self.path('Choose or import input data', 'input')
        if source is None: return
        model = 'tiny-classifier'
        if kind in AI_TEMPLATES or kind == 'custom':
            from .providers import Model
            configured = [(name, Model.parse(raw)) for name, raw in sorted(models(self.root).items())]
            available = [(name, name) for name, cfg in configured if not cfg.external and cfg.structured]
            if not available:
                self.ui.line('No configured local structured output model. Use Local AI and models or Studio first.'); return
            model = self.ui.choose('Choose a local model', available)
            if model is None: return
        query = self.ui.ask('Question to answer') if kind in ('local-qa', 'research-synthesis') else None
        output = self.ui.ask('Output path', f'output/{kind}-{uuid.uuid4().hex[:8]}.jsonl')
        safe_path(self.root, output, write=True)
        if kind == 'custom':
            from .planner import generate
            from .providers import make_provider
            objective = self.ui.ask('Describe what you want to achieve (blank to cancel)')
            if not objective: return
            self.ui.line('The objective is sent to your configured local model. Review the proposed workflow before running it.')
            if not self.ui.yes('Generate workflow proposal'): return
            self.ui.line('Generating proposal ...')
            selected = Model.parse(models(self.root)[model])
            if selected.external or not selected.structured:
                raise PipelineError('Selected model is no longer a local structured output connection')
            pipeline = asyncio.run(generate(make_provider(selected), {
                'source':{'path':source}, 'destination':output, 'model':model,
                'instruction':objective, 'name':'custom-workflow'}))
        else:
            pipeline = pipeline_template(kind, source, output, model, query=query)
        with self.engine() as engine:
            order = engine.validate(pipeline)
            self.ui.line('Workflow: ' + ' > '.join(order))
            if kind == 'custom':
                for node in pipeline.nodes:
                    self.ui.line(f"  {node.id} | {node.kind} | {node.config.get('objective','')}")
            self.ui.line('Output: ' + output)
            action = self.ui.choose('Ready to process', [('Run now', 'run'), ('Save workflow', 'save'), ('Save and run', 'both')])
            if action in ('save', 'both'):
                dest = self.ui.ask('Save workflow', f'pipelines/{kind}-{uuid.uuid4().hex[:8]}.json')
                save_definition(self.root, dest, json.dumps(pipeline.snapshot()), engine)
                self.ui.line('Saved: ' + dest)
            if action in ('run', 'both'):
                self.execute(engine, pipeline)

    def execute(self, engine, pipeline):
        if not pipeline.local_only and not self.ui.yes('This workflow allows external connections. Run with that permission'):
            return
        engine.on_event = lambda run, node, status: self.ui.line(f'  {node}: {status}')
        result = asyncio.run(engine.run(pipeline))
        self.ui.status('Workflow', 'OK' if result['status']=='completed' else 'REVIEW', result['status'])
        self.ui.line('Run ID: ' + result['id'])
        self.ui.line('Inspect results from the main menu.')

    def workflows(self):
        action = self.ui.choose('Saved workflows', [('Run workflow', 'run'), ('Validate workflow', 'validate'), ('Advanced terminal builder', 'builder')])
        if action == 'builder': self.command('builder')
        elif action:
            path = self.path('Choose workflow', 'pipelines', {'.json', '.toml'})
            if path is not None:
                pipeline = load_definition(safe_path(self.root,path))
                with self.engine() as engine:
                    order = engine.validate(pipeline)
                    self.ui.line('Workflow: ' + ' > '.join(order))
                    if action == 'validate': self.ui.status('Validation','OK')
                    elif self.ui.yes('Run this workflow'): self.execute(engine,pipeline)

    def get_manager(self):
        if self.manager is None:
            from .managed_ai import Manager
            self.manager = Manager(self.root)
        return self.manager

    def wait_managed(self, manager):
        previous = None
        try:
            while True:
                state = manager.status()
                percent = int(100 * state['completed']/state['total']) if state['total'] else None
                current = (state['phase'], percent // 10 * 10 if percent is not None else None)
                if current != previous:
                    self.ui.line(current[0] + (f' ({current[1]}%)' if current[1] is not None else ''))
                    previous = current
                if not state['busy']:
                    if state.get('error'): self.ui.line('Local AI: ' + state['error'])
                    if state['running']: self.ui.line('Local AI is running while this terminal menu remains open.')
                    return
                time.sleep(.5)
        except KeyboardInterrupt:
            manager.stop()
            raise

    def local_ai(self):
        from .local_ai import model_catalogue
        from .setup import discover_local, configure_local
        from .cli import models
        while True:
            manager = self.get_manager(); state = manager.status()
            self.ui.line('Managed runtime: ' + state['phase'])
            actions = [('Install a local model (internet required)', 'install'), ('Find and connect existing local models', 'discover'), ('List configured connections', 'list'), ('Test a configured local model', 'test'), ('Connect a different runtime or endpoint', 'preset')]
            if state['installed'] and not state['running'] and not state['busy']:
                actions.append(('Start installed local AI offline', 'start'))
            if state['running'] or state['busy']:
                actions.append(('Stop managed local AI', 'stop'))
            action = self.ui.choose('Local AI and models', actions)
            if action is None: return
            if action == 'install':
                if state['running'] or state['busy']:
                    self.ui.line('Stop the existing managed runtime before installing.'); continue
                catalogue = model_catalogue(self.root)
                info = catalogue['hardware']; ram = info['ram_bytes']; disk = info['workspace_free_bytes']
                self.ui.line(f"System RAM: {ram/1024**3:.1f} GiB" if ram else 'System RAM: unknown')
                self.ui.line(f"Free storage: {disk/1024**3:.1f} GiB" if disk else 'Free storage: unknown')
                rows = sorted(catalogue['models'], key=lambda r: (r['fit']!='candidate', r['download_gb_estimate']))
                tag = self.ui.choose('Choose a model (fit is estimated)', [(f"{r['tag']} | {r['download_gb_estimate']} GB | {r['fit']}", r['tag']) for r in rows])
                if tag is None or not self.ui.yes('Contact the model registry to prepare a download plan'): continue
                plan = manager.plan(tag); self.ui.json(plan)
                if self.ui.yes('Approve the runtime and model download'):
                    manager.start(plan_id=plan['id'], approved=True); self.wait_managed(manager)
            elif action == 'start':
                manager.start(restart=True); self.wait_managed(manager)
            elif action == 'stop': manager.stop()
            elif action == 'list':
                self.ui.line('tiny-classifier (built in)')
                for name, cfg in sorted(models(self.root).items()):
                    self.ui.line(f"{name}: {cfg.get('model','')} ({'external' if cfg.get('external') else 'local'})")
            elif action == 'discover':
                if not self.ui.yes('Probe known loopback inference endpoints'): continue
                rows = asyncio.run(discover_local())
                choices = [(f"{row['service']} | {model}", (row['service'], model)) for row in rows for model in row['models']]
                if not choices:
                    self.ui.line('No local models found. Start your runtime or use managed installation.'); continue
                found = self.ui.choose('Discovered models', choices)
                if found is not None:
                    name = self.ui.ask('New connection name', 'local-primary')
                    configure_local(self.root, *found, name)
                    self.ui.status('Connection saved','OK',name)
                    self.ui.line('Capabilities are not yet verified. A loopback endpoint alone does not prove offline operation.')
                    if self.ui.yes('Test structured output now using a synthetic prompt'):
                        self.test_model(name,'json')
            elif action == 'preset': self.connect_preset()
            elif action == 'test':
                available = [(name,name) for name,cfg in sorted(models(self.root).items()) if not cfg.get('external')]
                if not available:
                    self.ui.line('No local connections configured.'); continue
                name = self.ui.choose('Select a connection', available)
                if name:
                    mode = self.ui.choose('Synthetic capability test', [('Structured JSON','json'),('Tool calling','tool'),('Embeddings','embedding')])
                    if mode: self.test_model(name,mode)

    def connect_preset(self):
        from dataclasses import asdict
        from .local_ai import RUNTIMES, local_config, probe_runtime
        from .editing import save_model
        runtime = self.ui.choose('Choose an inference runtime', [(name,name) for name in RUNTIMES])
        if runtime is None: return
        base, _, _, instructions = RUNTIMES[runtime]
        self.ui.line(instructions)
        endpoint = self.ui.ask('Local API URL',base)
        key_env = self.ui.ask('API key environment variable name (blank if none)')
        if not self.ui.yes('Probe this loopback endpoint'): return
        found = asyncio.run(probe_runtime(runtime,endpoint,key_env))
        if not found['models']:
            self.ui.line('No models available. Load a local model in the runtime and try again.'); return
        model = self.ui.choose('Choose installed model', [(name,name) for name in found['models']])
        if model is None: return
        profile = local_config(runtime,model,url=endpoint,key_env=key_env,
                               require_local_model=RUNTIMES[runtime][1]=='ollama',
                               context_tokens=8192 if RUNTIMES[runtime][1]=='ollama' else 0)
        name = self.ui.ask('Connection name','local-primary')
        save_model(self.root,name,asdict(profile))
        self.ui.status('Connection saved','OK',name)
        self.ui.line('A reachable loopback endpoint does not prove offline isolation.')
        if self.ui.yes('Test structured output using a synthetic prompt'):
            self.test_model(name,'json')

    def test_model(self, name, mode):
        from dataclasses import asdict, replace
        from .cli import models
        from .editing import save_model
        from .local_ai import capability_probe
        from .providers import Model
        original = Model.parse(models(self.root)[name])
        if original.external: raise PipelineError('Only local model capability tests are available in this menu')
        flag = {'json':'structured','tool':'tools','embedding':'embeddings'}[mode]
        candidate = replace(original, **{flag:True})
        result = asyncio.run(capability_probe(candidate, mode))
        self.ui.status('Synthetic '+mode+' probe', 'OK' if result['passed'] else 'FAIL')
        if result['passed'] and not getattr(original,flag):
            # Managed profiles are immutable receipts; manual editing would break restart.
            from .managed_ai import URL
            if original.require_local_model and original.expected_digest and original.base_url == URL:
                self.ui.line('Managed profile retained. Use its verified capabilities or reinstall through managed setup.')
            elif self.ui.yes('Enable this tested capability for '+name):
                if Model.parse(models(self.root)[name]) != original:
                    raise PipelineError('Connection changed during test; retry')
                save_model(self.root,name,asdict(candidate),replace=True)
                self.ui.status('Capability saved','OK')

    def automations(self):
        from .automation import Automations
        action = self.ui.choose('Automations', [('View schedules','list'),('Create schedule','add'),('Enable or disable schedule','toggle'),('Run due jobs once','tick'),('Start worker (Ctrl+C to return)','worker'),('Delete schedule','delete')])
        if action is None: return
        if action in ('tick','worker'):
            if self.ui.yes('Execute enabled due workflows'):
                self.command('automations',action)
            return
        a = Automations(self.root)
        try:
            rows = a.list()
            if action == 'list':
                if not rows: self.ui.line('No schedules yet.')
                for row in rows:
                    trigger = parse_json(row['trigger'])
                    self.ui.line(f"{row['id']} | {trigger['mode']} | {'enabled' if row['enabled'] else 'disabled'} | {row['last_status']}")
            elif action == 'add':
                path = self.path('Choose saved workflow', 'pipelines', {'.json','.toml'})
                if path is None: return
                pipeline = load_definition(safe_path(self.root,path))
                mode = self.ui.choose('Trigger', [('Every N minutes','interval'),('Every day (UTC)','daily'),('Selected weekdays (UTC)','weekly'),('New file','folder'),('Modified file','modified')])
                if mode is None: return
                name = self.ui.ask('Schedule name'); settings = {'mode':mode}
                if mode == 'interval': settings['minutes'] = int(self.ui.ask('Interval in minutes','15'))
                elif mode in ('daily','weekly'):
                    settings['at'] = self.ui.ask('UTC time HH:MM','09:00')
                    if mode=='weekly': settings['days'] = [int(x) for x in self.ui.ask('Weekdays (0 Monday to 6 Sunday, comma separated)','0,1,2,3,4').split(',')]
                else:
                    node = self.ui.choose('Input node to bind files to', [(n.id,n.id) for n in pipeline.nodes if n.kind=='input'])
                    if node is None: return
                    settings.update(folder=self.ui.ask('Watch folder','input'), pattern=self.ui.ask('Filename pattern','*'), input_id=node)
                a.add(name,pipeline,**settings)
                if self.ui.yes('Enable this schedule now'): a.enable(name,True)
                self.ui.line('Schedule saved. Start the worker or use Studio to execute due jobs.')
            else:
                if not rows: self.ui.line('No schedules yet.'); return
                name = self.ui.choose('Choose schedule', [(r['id'],r['id']) for r in rows])
                if name is None: return
                if action=='delete':
                    if self.ui.yes('Delete schedule '+name): a.delete(name)
                else:
                    enabled = next(r['enabled'] for r in rows if r['id']==name)
                    if self.ui.yes(('Disable ' if enabled else 'Enable ')+name): a.enable(name,not enabled)
        finally: a.close()

    def results(self):
        from .storage import Store
        from .management import preview
        action = self.ui.choose('Results and history', [('Recent executions','runs'),('Inspect output artifact','artifacts'),('List interrupted executions','interrupted'),('Resume an execution','resume')])
        if action is None: return
        if action=='interrupted': self.command('runs','interrupted'); return
        store = Store(self.root,journal_only=True)
        try:
            if action in ('runs','resume'):
                rows = store.run_rows(30)
                if not rows: self.ui.line('No runs yet. Create or run a workflow first.'); return
                rid = self.ui.choose('Choose execution', [(f"{r['id'][:12]} | {r['pipeline']} | {r['status']}", r['id']) for r in rows])
                if rid is not None:
                    if action=='runs':
                        run = store.run(rid)
                        self.ui.line(f"Run {rid} | {run['status']}")
                        for node in store.node_rows(rid).values():
                            self.ui.line(f"  {node['id']} | {node['status']}")
                        if self.ui.yes('Show full run details'): self.command('runs','inspect',rid)
                    elif self.ui.yes('Resume this execution without blanket approval'):
                        from .contracts import Pipeline
                        original = Pipeline.parse(parse_json(store.run(rid)['snapshot']))
                        if original.local_only or self.ui.yes('This execution allows external connections. Resume with that permission'):
                            self.command('runs','resume',rid)
            else:
                rows = store.artifact_rows(30)
                if not rows: self.ui.line('No artifacts yet.'); return
                choices = []
                seen = set()
                for row in reversed(rows):
                    data = parse_json(row['artifact'])
                    digest = data['digest']
                    if digest in seen: continue
                    seen.add(digest)
                    label = row['id'] + (' (export receipt)' if row['id']=='export' else '')
                    choices.append((f"{label} | {digest[:16]} | {data['records']} records",digest))
                digest = self.ui.choose('Choose artifact', choices)
                if digest: self.ui.json(preview(store,digest,20))
        finally: store.close()

    def system(self):
        from .preflight import preflight
        action = self.ui.choose('System and security', [('Repeat local checks','local'),('Run live advisory and version checks','online'),('View full last preflight report','report'),('Package inventory and SBOM','sbom'),('Create workspace backup','backup'),('Restore snapshot to new workspace','restore')])
        if action is None: return
        if action in ('local','online'):
            if action=='online' and not self.ui.yes('Send package names and versions to public advisory services'): return
            self.report = preflight(self.root,online=action=='online'); show_preflight(self.ui,self.report)
            if not local_ready(self.report,development=self.development):
                self.blocked = True
                self.ui.line('New security or system findings. Ending session until reviewed.')
            elif action=='online' and not self.report['dependency_coverage_complete']:
                if not self.ui.yes('Online coverage incomplete. Continue with local checks only'): self.blocked=True
        elif action=='report': self.ui.json(self.report)
        elif action=='sbom': self.command('sbom')
        elif action in ('backup','restore'):
            if self.manager is not None and (self.manager.status()['running'] or self.manager.status()['busy']):
                self.ui.line('Stop managed local AI before taking or restoring a snapshot.'); return
            if not self.ui.yes('All other workspace writers are stopped and the snapshot source is trusted'): return
            if action=='restore':
                source = self.ui.ask('Snapshot directory (blank to cancel)')
                if not source: return
                destination = self.ui.ask('New destination directory (blank to cancel)')
                if destination:
                    from .workspace_backup import restore
                    self.ui.json(restore(Path(source),Path(destination)))
                    self.ui.line('Restored to a new workspace. Launch with --root to use it.')
            else:
                destination = self.ui.ask('New destination directory (blank to cancel)')
                if destination: self.command('workspace',action,destination,'--offline-confirm')
