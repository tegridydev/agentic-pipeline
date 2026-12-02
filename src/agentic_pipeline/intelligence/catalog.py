"""Stable catalogue and native version-2 workflow generator."""
from pathlib import Path
from ..contracts import Pipeline, ident, ConfigError
from .contracts import REVIEW, require
from ..prompting import REVIEW as REVIEW_PROMPT, REVIEW_DECISION
from .domains import language, data, business, software, knowledge

SPECS = {s.name: s for s in (language.SPEC, *knowledge.SPECS, *data.SPECS, *business.SPECS, *software.SPECS)}
MAX_CASES = 250


def definition(kind, source, destination, model='local-primary', *, reviewer_model=None):
    spec = SPECS[kind]
    ident(model)
    reviewer_model = ident(reviewer_model if reviewer_model is not None else model)
    if 'tiny-classifier' in (model, reviewer_model): raise ConfigError('Instruction-following model required')
    if not isinstance(source,str) or not isinstance(destination,str) or Path(source).suffix.lower()!='.jsonl' or Path(destination).suffix.lower()!='.jsonl': raise ConfigError('Prepared JSONL input and output required')
    nodes = []
    def node(id, kind, deps=(), **config):
        nodes.append({'id': id, 'kind': kind, 'depends_on': list(deps), 'config': config})
    def agent(id, parent, objective, schema):
        node(id, 'agent', (parent,), model=reviewer_model if id=='reviewer' else model, objective=f'Role: {id}. '+objective, schema=schema, iterations=2, repairs=1, tools=[])
        nodes[-1]['timeout'] = 86400
    node('input', 'input', path=source)
    node('check-input', 'validate', ('input',), schema=spec.input_schema)
    agent('specialist', 'check-input', spec.objective, spec.output_schema)
    node('attach-candidate', 'join', ('check-input', 'specialist'), left_key='case_id', right_key='case_id', mode='left', max_right_records=MAX_CASES)
    agent('reviewer', 'attach-candidate', REVIEW_PROMPT + spec.review + REVIEW_DECISION, REVIEW)
    node('flatten-candidate', 'flatten', ('attach-candidate',))
    node('candidate-report', 'join', ('flatten-candidate','reviewer'),left_key='left.case_id',right_key='case_id',mode='left',max_right_records=MAX_CASES)
    node('export','output',('candidate-report',),path=destination)
    raw = {'version':2,'id':kind,'local_only':True,'cache':False,'on_error':'stop',
           'limits':{'concurrency':2,'max_records':MAX_CASES,'max_bytes':32*1024**2,'timeout':86400,'model_requests':MAX_CASES*4,'tool_calls':0,'context_chars':64000,'output_tokens':2048,'provider_concurrency':1,'total_records':MAX_CASES*20,'total_bytes':256*1024**2,'total_tokens':0,'total_retries':0},'nodes':nodes}
    Pipeline.parse(raw)
    return raw
