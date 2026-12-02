"""Studio system operations."""
from __future__ import annotations
from ...contracts import ConfigError
from ...engine import BUILTINS
from ...workflows import OBJECTIVES
from ...backends import atomic_json
from ...application import models
from ...setup import health


def get_nodes(self, data):
    configured = models(self.root)
    return {'kinds': sorted(BUILTINS), 'objectives': list(OBJECTIVES), 'models': ['tiny-classifier', *sorted((k for k, v in configured.items() if not v.get('embeddings')))], 'embedding_models': sorted((k for k, v in configured.items() if v.get('embeddings') and (not v.get('external'))))}


def get_status(self, data):
    return self.status()


def get_health(self, data):
    return self.setup_report


def get_health_check(self, data):
    return health(self.root)


def get_preferences(self, data):
    return self.preferences()


def post_preferences(self, data):
    if set(data) != {'theme', 'start_managed'} or data['theme'] not in ('Mocha', 'Macchiato', 'Frappé', 'Latte') or type(data['start_managed']) is not bool:
        raise ConfigError('Invalid Studio preferences')
    with self.lock:
        atomic_json(self._preferences_path(), data)
    return self.preferences()
