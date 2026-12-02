"""Public template API. Implementation lives in template_library/ and intelligence/."""
from .template_library.classic import TEMPLATE_NAMES, AI_TEMPLATES, pipeline_template as _classic
from .template_library.roles import ROLES, TEXT_SCHEMA, agent_template
from .template_library.schemas import (SEVERITY_SCHEMA, LATENCY_SCHEMA, TICKET_INPUT, MEETING_INPUT, TICKET_OUTPUT, MEETING_OUTPUT)


def pipeline_template(kind, source, destination, model='tiny-classifier', *, query=None, source_options=None):
    from .intelligence.catalog import SPECS, definition
    from .contracts import Pipeline, ConfigError
    if kind in SPECS:
        if source_options or query:
            raise ConfigError('Intelligence templates require prepared JSONL packets')
        return Pipeline.parse(definition(kind, source, destination, model))
    return _classic(kind, source, destination, model, query=query, source_options=source_options)
