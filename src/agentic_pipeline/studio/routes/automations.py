"""Studio automations operations."""
from __future__ import annotations
from ...contracts import Pipeline, ConfigError
from ...automation import Automations


def request(self, method, path, data):
    a = Automations(self.root)
    try:
        if method == 'GET':
            if path == '/automations/attempts':
                return a.attempts()
            if path == '/automations':
                return a.list()
            raise ConfigError('Unknown automation operation')
        if path == '/automations':
            a.add(data['name'], Pipeline.parse(data['pipeline']), mode=data.get('mode', 'interval'), minutes=data.get('minutes', 15), folder=data.get('folder', 'input'), pattern=data.get('pattern', '*'), input_id=data.get('input_id', 'input'), at=data.get('at', '09:00'), days=data.get('days'))
        elif path == '/automations/enable':
            a.enable(data['name'], data['enabled'] is True)
        elif path == '/automations/delete':
            a.delete(data['name'])
        else:
            raise ConfigError('Unknown automation operation')
        return {'saved': True}
    finally:
        a.close()
