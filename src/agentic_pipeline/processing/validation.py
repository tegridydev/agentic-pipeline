"""Configuration contracts for extended record processors."""
from ..contracts import ConfigError, fields, integer
EXTRA_PROCESSORS = {'cast', 'fill_missing', 'profile', 'chunk', 'hash', 'retrieve', 'replace_text', 'flatten', 'sort', 'group', 'statistics'}

def validate_extra(kind, cfg):
    if kind in ('profile', 'hash'):
        fields(cfg, [])
    elif kind == 'replace_text':
        fields(cfg, ['field', 'old', 'new'])
        if any((not isinstance(cfg.get(k), str) for k in ('field', 'old', 'new'))) or not cfg['old']:
            raise ConfigError('Text replacement requires field, nonempty old and new strings')
    elif kind == 'flatten':
        fields(cfg, [])
    elif kind in ('sort', 'group', 'statistics'):
        fields(cfg, ['field', 'max_items'] + (['descending'] if kind == 'sort' else []))
        if not isinstance(cfg.get('field'), str) or not cfg['field']:
            raise ConfigError('Field required')
        integer(cfg.get('max_items', 10000), 'max_items', 1, 100000)
        if kind == 'sort' and type(cfg.get('descending', False)) is not bool:
            raise ConfigError('Invalid sort direction')
    elif kind == 'cast':
        fields(cfg, ['types'])
        types = cfg.get('types')
        if not isinstance(types, dict) or not types or any((v not in ('string', 'integer', 'number', 'boolean') for v in types.values())):
            raise ConfigError('Invalid cast types')
    elif kind == 'fill_missing':
        fields(cfg, ['defaults'])
        if not isinstance(cfg.get('defaults'), dict):
            raise ConfigError('Missing defaults')
    elif kind == 'chunk':
        fields(cfg, ['size', 'overlap'])
        size = integer(cfg.get('size', 1000), 'chunk size', 1, 100000)
        integer(cfg.get('overlap', 0), 'overlap', 0, size - 1)
    elif kind == 'retrieve':
        fields(cfg, ['query', 'limit'])
        if not isinstance(cfg.get('query'), str) or not cfg['query'] or len(cfg['query']) > 1000:
            raise ConfigError('Retrieval query required')
        integer(cfg.get('limit', 5), 'limit', 1, 100)
