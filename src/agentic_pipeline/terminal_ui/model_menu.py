"""ModelMenu responsibilities for the interactive terminal."""
from __future__ import annotations
import asyncio
import time
from ..contracts import PipelineError

class ModelMenu:
    def get_manager(self):
        if self.manager is None:
            from ..managed_ai import Manager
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
                    if state.get('error'):
                        self.ui.line('Local AI: ' + state['error'])
                    if state['running']:
                        self.ui.line('Local AI is running while this terminal menu remains open.')
                    return
                time.sleep(.5)
        except KeyboardInterrupt:
            manager.stop()
            raise

    def local_ai(self):
        from ..local_ai import model_catalogue
        from ..setup import discover_local, configure_local
        from ..application import models
        while True:
            manager = self.get_manager()
            state = manager.status()
            self.ui.line('Managed runtime: ' + state['phase'])
            actions = [('Install a local model (internet required)', 'install'), ('Find and connect existing local models', 'discover'), ('List configured connections', 'list'), ('Test a configured local model', 'test'), ('Connect a different runtime or endpoint', 'preset')]
            if state['installed'] and not state['running'] and not state['busy']:
                actions.append(('Start installed local AI offline', 'start'))
            if state['running'] or state['busy']:
                actions.append(('Stop managed local AI', 'stop'))
            action = self.ui.choose('Local AI and models', actions)
            if action is None:
                return
            if action == 'install':
                if state['running'] or state['busy']:
                    self.ui.line('Stop the existing managed runtime before installing.')
                    continue
                catalogue = model_catalogue(self.root)
                info = catalogue['hardware']
                ram = info['ram_bytes']
                disk = info['workspace_free_bytes']
                self.ui.line(f"System RAM: {ram/1024**3:.1f} GiB" if ram else 'System RAM: unknown')
                self.ui.line(f"Free storage: {disk/1024**3:.1f} GiB" if disk else 'Free storage: unknown')
                rows = sorted(catalogue['models'], key=lambda r: (r['fit']!='candidate', r['download_gb_estimate']))
                tag = self.ui.choose('Choose a model (fit is estimated)', [(f"{r['tag']} | {r['download_gb_estimate']} GB | {r['fit']}", r['tag']) for r in rows])
                if tag is None or not self.ui.yes('Contact the model registry to prepare a download plan'):
                    continue
                plan = manager.plan(tag)
                self.ui.json(plan)
                if self.ui.yes('Approve the runtime and model download'):
                    manager.start(plan_id=plan['id'], approved=True)
                    self.wait_managed(manager)
            elif action == 'start':
                manager.start(restart=True)
                self.wait_managed(manager)
            elif action == 'stop':
                manager.stop()
            elif action == 'list':
                self.ui.line('tiny-classifier (built in)')
                for name, cfg in sorted(models(self.root).items()):
                    self.ui.line(f"{name}: {cfg.get('model','')} ({'external' if cfg.get('external') else 'local'})")
            elif action == 'discover':
                if not self.ui.yes('Probe known loopback inference endpoints'):
                    continue
                rows = asyncio.run(discover_local())
                choices = [(f"{row['service']} | {model}", (row['service'], model)) for row in rows for model in row['models']]
                if not choices:
                    self.ui.line('No local models found. Start your runtime or use managed installation.')
                    continue
                found = self.ui.choose('Discovered models', choices)
                if found is not None:
                    name = self.ui.ask('New connection name', 'local-primary')
                    configure_local(self.root, *found, name)
                    self.ui.status('Connection saved','OK',name)
                    self.ui.line('Capabilities are not yet verified. A loopback endpoint alone does not prove offline operation.')
                    if self.ui.yes('Test structured output now using a synthetic prompt'):
                        self.test_model(name,'json')
            elif action == 'preset':
                self.connect_preset()
            elif action == 'test':
                available = [(name,name) for name,cfg in sorted(models(self.root).items()) if not cfg.get('external')]
                if not available:
                    self.ui.line('No local connections configured.')
                    continue
                name = self.ui.choose('Select a connection', available)
                if name:
                    mode = self.ui.choose('Synthetic capability test', [('Structured JSON','json'),('Tool calling','tool'),('Embeddings','embedding')])
                    if mode:
                        self.test_model(name,mode)

    def connect_preset(self):
        from dataclasses import asdict
        from ..local_ai import RUNTIMES, local_config, probe_runtime
        from ..editing import save_model
        runtime = self.ui.choose('Choose an inference runtime', [(name,name) for name in RUNTIMES])
        if runtime is None:
            return
        base, _, _, instructions = RUNTIMES[runtime]
        self.ui.line(instructions)
        endpoint = self.ui.ask('Local API URL',base)
        key_env = self.ui.ask('API key environment variable name (blank if none)')
        if not self.ui.yes('Probe this loopback endpoint'):
            return
        found = asyncio.run(probe_runtime(runtime,endpoint,key_env))
        if not found['models']:
            self.ui.line('No models available. Load a local model in the runtime and try again.')
            return
        model = self.ui.choose('Choose installed model', [(name,name) for name in found['models']])
        if model is None:
            return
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
        from ..application import models
        from ..editing import save_model
        from ..local_ai import capability_probe
        from ..providers import Model
        original = Model.parse(models(self.root)[name])
        if original.external:
            raise PipelineError('Only local model capability tests are available in this menu')
        flag = {'json':'structured','tool':'tools','embedding':'embeddings'}[mode]
        candidate = replace(original, **{flag:True})
        result = asyncio.run(capability_probe(candidate, mode))
        self.ui.status('Synthetic '+mode+' probe', 'OK' if result['passed'] else 'FAIL')
        if result['passed'] and not getattr(original,flag):
            # Managed profiles are immutable receipts; manual editing would break restart.
            from ..managed_ai import URL
            if original.require_local_model and original.expected_digest and original.base_url == URL:
                self.ui.line('Managed profile retained. Use its verified capabilities or reinstall through managed setup.')
            elif self.ui.yes('Enable this tested capability for '+name):
                if Model.parse(models(self.root)[name]) != original:
                    raise PipelineError('Connection changed during test; retry')
                save_model(self.root,name,asdict(candidate),replace=True)
                self.ui.status('Capability saved','OK')
