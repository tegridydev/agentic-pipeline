"""OperationsMenu responsibilities for the interactive terminal."""
from __future__ import annotations
from pathlib import Path
from ..contracts import load_definition
from ..contracts import parse_json
from ..security import safe_path
from .checks import show_preflight
from .checks import local_ready

class OperationsMenu:
    def automations(self):
        from ..automation import Automations
        action = self.ui.choose('Automations', [('View schedules','list'),('Create schedule','add'),('Enable or disable schedule','toggle'),('Run due jobs once','tick'),('Start worker (Ctrl+C to return)','worker'),('Delete schedule','delete')])
        if action is None:
            return
        if action in ('tick','worker'):
            if self.ui.yes('Execute enabled due workflows'):
                self.command('automations',action)
            return
        a = Automations(self.root)
        try:
            rows = a.list()
            if action == 'list':
                if not rows:
                    self.ui.line('No schedules yet.')
                for row in rows:
                    trigger = parse_json(row['trigger'])
                    self.ui.line(f"{row['id']} | {trigger['mode']} | {'enabled' if row['enabled'] else 'disabled'} | {row['last_status']}")
            elif action == 'add':
                path = self.path('Choose saved workflow', 'pipelines', {'.json','.toml'})
                if path is None:
                    return
                pipeline = load_definition(safe_path(self.root,path))
                mode = self.ui.choose('Trigger', [('Every N minutes','interval'),('Every day (UTC)','daily'),('Selected weekdays (UTC)','weekly'),('New file','folder'),('Modified file','modified')])
                if mode is None:
                    return
                name = self.ui.ask('Schedule name')
                settings = {'mode':mode}
                if mode == 'interval':
                    settings['minutes'] = int(self.ui.ask('Interval in minutes','15'))
                elif mode in ('daily','weekly'):
                    settings['at'] = self.ui.ask('UTC time HH:MM','09:00')
                    if mode=='weekly':
                        settings['days'] = [int(x) for x in self.ui.ask('Weekdays (0 Monday to 6 Sunday, comma separated)','0,1,2,3,4').split(',')]
                else:
                    node = self.ui.choose('Input node to bind files to', [(n.id,n.id) for n in pipeline.nodes if n.kind=='input'])
                    if node is None:
                        return
                    settings.update(folder=self.ui.ask('Watch folder','input'), pattern=self.ui.ask('Filename pattern','*'), input_id=node)
                a.add(name,pipeline,**settings)
                if self.ui.yes('Enable this schedule now'):
                    a.enable(name,True)
                self.ui.line('Schedule saved. Start the worker or use Studio to execute due jobs.')
            else:
                if not rows:
                    self.ui.line('No schedules yet.')
                    return
                name = self.ui.choose('Choose schedule', [(r['id'],r['id']) for r in rows])
                if name is None:
                    return
                if action=='delete':
                    if self.ui.yes('Delete schedule '+name):
                        a.delete(name)
                else:
                    enabled = next(r['enabled'] for r in rows if r['id']==name)
                    if self.ui.yes(('Disable ' if enabled else 'Enable ')+name):
                        a.enable(name,not enabled)
        finally:
            a.close()

    def results(self):
        from ..storage import Store
        from ..management import preview
        action = self.ui.choose('Results and history', [('Recent executions','runs'),('Inspect output artifact','artifacts'),('List interrupted executions','interrupted'),('Resume an execution','resume')])
        if action is None:
            return
        if action=='interrupted':
            self.command('runs','interrupted')
            return
        store = Store(self.root,journal_only=True)
        try:
            if action in ('runs','resume'):
                rows = store.run_rows(30)
                if not rows:
                    self.ui.line('No runs yet. Create or run a workflow first.')
                    return
                rid = self.ui.choose('Choose execution', [(f"{r['id'][:12]} | {r['pipeline']} | {r['status']}", r['id']) for r in rows])
                if rid is not None:
                    if action=='runs':
                        run = store.run(rid)
                        self.ui.line(f"Run {rid} | {run['status']}")
                        for node in store.node_rows(rid).values():
                            self.ui.line(f"  {node['id']} | {node['status']}")
                        if self.ui.yes('Show full run details'):
                            self.command('runs','inspect',rid)
                    elif self.ui.yes('Resume this execution without blanket approval'):
                        from ..contracts import Pipeline
                        original = Pipeline.parse(parse_json(store.run(rid)['snapshot']))
                        if original.local_only or self.ui.yes('This execution allows external connections. Resume with that permission'):
                            self.command('runs','resume',rid)
            else:
                rows = store.artifact_rows(30)
                if not rows:
                    self.ui.line('No artifacts yet.')
                    return
                choices = []
                seen = set()
                for row in reversed(rows):
                    data = parse_json(row['artifact'])
                    digest = data['digest']
                    if digest in seen:
                        continue
                    seen.add(digest)
                    label = row['id'] + (' (export receipt)' if row['id']=='export' else '')
                    choices.append((f"{label} | {digest[:16]} | {data['records']} records",digest))
                digest = self.ui.choose('Choose artifact', choices)
                if digest:
                    self.ui.json(preview(store,digest,20))
        finally:
            store.close()

    def system(self):
        from ..preflight import preflight
        action = self.ui.choose('System and security', [('Repeat local checks','local'),('Run live advisory and version checks','online'),('View full last preflight report','report'),('Package inventory and SBOM','sbom'),('Create workspace backup','backup'),('Restore snapshot to new workspace','restore')])
        if action is None:
            return
        if action in ('local','online'):
            if action=='online' and not self.ui.yes('Send package names and versions to public advisory services'):
                return
            self.report = preflight(self.root,online=action=='online')
            show_preflight(self.ui,self.report)
            if not local_ready(self.report,development=self.development):
                self.blocked = True
                self.ui.line('New security or system findings. Ending session until reviewed.')
            elif action=='online' and not self.report['dependency_coverage_complete']:
                if not self.ui.yes('Online coverage incomplete. Continue with local checks only'):
                    self.blocked=True
        elif action=='report':
            self.ui.json(self.report)
        elif action=='sbom':
            self.command('sbom')
        elif action in ('backup','restore'):
            if self.manager is not None and (self.manager.status()['running'] or self.manager.status()['busy']):
                self.ui.line('Stop managed local AI before taking or restoring a snapshot.')
                return
            if not self.ui.yes('All other workspace writers are stopped and the snapshot source is trusted'):
                return
            if action=='restore':
                source = self.ui.ask('Snapshot directory (blank to cancel)')
                if not source:
                    return
                destination = self.ui.ask('New destination directory (blank to cancel)')
                if destination:
                    from ..workspace_backup import restore
                    self.ui.json(restore(Path(source),Path(destination)))
                    self.ui.line('Restored to a new workspace. Launch with --root to use it.')
            else:
                destination = self.ui.ask('New destination directory (blank to cancel)')
                if destination:
                    self.command('workspace',action,destination,'--offline-confirm')
