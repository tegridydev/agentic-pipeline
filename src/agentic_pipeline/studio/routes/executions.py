"""Studio executions operations."""
from __future__ import annotations
import uuid
from pathlib import Path
from ...contracts import Pipeline
from ...security import safe_path


def post_run(self, data):
    p = Pipeline.parse(data['pipeline'])
    renamed = {}
    if data.get('fresh_outputs') is True:
        raw = p.snapshot()
        for node in raw['nodes']:
            if node['kind'] != 'output':
                continue
            old = node['config'].get('path')
            target = safe_path(self.root, old, write=True)
            if target.exists():
                if old not in renamed:
                    relative = Path(old)
                    renamed[old] = relative.with_name(relative.stem + '-' + uuid.uuid4().hex[:12] + relative.suffix).as_posix()
                node['config']['path'] = renamed[old]
        p = Pipeline.parse(raw)
    return {**self._start(p, allow_external=data.get('allow_external') is True), 'renamed': renamed}


def post_resume(self, data):
    return self._start(rid=data['id'], approve=data.get('approve') is True, allow_external=data.get('allow_external') is True)


def post_worker(self, data):
    if data.get('enabled') is True:
        self._worker()
    else:
        self.worker_stop.set()
    return self.status()
