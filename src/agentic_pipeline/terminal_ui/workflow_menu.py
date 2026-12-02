"""WorkflowMenu responsibilities for the interactive terminal."""
from __future__ import annotations
import asyncio
import itertools
import json
from pathlib import Path
import uuid
from ..contracts import PipelineError
from ..contracts import load_definition
from ..security import safe_path

class WorkflowMenu:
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
        if folder == 'input':
            options.append(('Import a file from your computer', imported))
        choice = self.ui.choose(title, options)
        if choice is imported:
            from ..workflows import import_file
            source = self.ui.ask('File path (blank to cancel)')
            if not source or not self.ui.yes('Copy this file into the workspace'):
                return None
            # Expand only ~, not shell expressions. The existing import helper enforces size and format limits.
            choice = import_file(self.root, Path(source).expanduser())
            self.ui.line('Imported: ' + choice)
        if choice is manual:
            choice = self.ui.ask('Path') or None
        if choice is not None:
            safe_path(self.root, choice)
        return choice

    def quick(self):
        from ..templates import TEMPLATE_NAMES, AI_TEMPLATES, pipeline_template
        from ..intelligence.catalog import SPECS
        from ..application import models
        from ..editing import save_definition
        labels = {'clean':'Clean and deduplicate data','profile':'Profile a dataset','classify':'Classify text with built in classifier','hash':'Calculate record hashes','convert':'Convert data format','document-extraction':'Extract document facts','multi-agent-analysis':'Analyse with multiple agents','research-synthesis':'Synthesise supplied evidence','record-enrichment':'Enrich records','local-qa':'Answer questions from local data','generator-reviewer':'Generate and review a report','data-quality-audit':'Audit dataset quality','event-severity-summary':'Summarise event severity','latency-statistics':'Calculate latency statistics','support-ticket-triage':'Triage support tickets','meeting-action-items':'Extract meeting actions'}
        kind = self.ui.choose('What do you want to achieve?', [(labels[k] + (' (AI)' if k in AI_TEMPLATES else ''), k) for k in TEMPLATE_NAMES] + [('Describe a custom objective (AI)', 'custom'), ('Intelligence suite (AI)', 'intelligence')])
        if kind == 'intelligence':
            kind = self.ui.choose('Choose an intelligence workflow', [(s.title,k) for k,s in SPECS.items()])
            if kind is not None:
                self.ui.line('Prepared JSONL packets required. See docs/intelligence.md. Candidate output must be independently audited.')
        if kind is None:
            return
        source = self.path('Choose or import input data', 'input')
        if source is None:
            return
        if kind in SPECS and Path(source).suffix.lower()!='.jsonl':
            raise PipelineError('Intelligence input must be prepared JSONL')
        model = 'tiny-classifier'
        if kind in AI_TEMPLATES or kind in SPECS or kind == 'custom':
            from ..providers import Model
            configured = [(name, Model.parse(raw)) for name, raw in sorted(models(self.root).items())]
            available = [(name, name) for name, cfg in configured if not cfg.external and cfg.structured]
            if not available:
                self.ui.line('No configured local structured output model. Use Local AI and models or Studio first.')
                return
            model = self.ui.choose('Choose a local model', available)
            if model is None:
                return
        query = self.ui.ask('Question to answer') if kind in ('local-qa', 'research-synthesis') else None
        output = self.ui.ask('Output path', f'output/{kind}-{uuid.uuid4().hex[:8]}.jsonl')
        safe_path(self.root, output, write=True)
        if kind in SPECS and Path(output).suffix.lower()!='.jsonl':
            raise PipelineError('Intelligence output must be JSONL')
        if kind == 'custom':
            from ..planner import generate
            from ..providers import make_provider
            objective = self.ui.ask('Describe what you want to achieve (blank to cancel)')
            if not objective:
                return
            self.ui.line('The objective is sent to your configured local model. Review the proposed workflow before running it.')
            if not self.ui.yes('Generate workflow proposal'):
                return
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
        if action == 'builder':
            self.command('builder')
        elif action:
            path = self.path('Choose workflow', 'pipelines', {'.json', '.toml'})
            if path is not None:
                pipeline = load_definition(safe_path(self.root,path))
                with self.engine() as engine:
                    order = engine.validate(pipeline)
                    self.ui.line('Workflow: ' + ' > '.join(order))
                    if action == 'validate':
                        self.ui.status('Validation','OK')
                    elif self.ui.yes('Run this workflow'):
                        self.execute(engine,pipeline)
