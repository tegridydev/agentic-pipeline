"""Strict JSON configuration contracts; no executable expressions."""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import Any
import json, math
from .validation_primitives import identifier
from pathlib import Path

class PipelineError(Exception): pass
class ConfigError(PipelineError): pass
class Denied(PipelineError): pass
class BudgetError(PipelineError): pass
class TransientError(PipelineError): pass
class RecordLimitError(PipelineError): pass
class ApprovalRequired(PipelineError): pass
class PauseRequested(PipelineError): pass


def canonical(value: Any) -> str:
    return _ENCODER.encode(value)

def _pairs(items):
    result={}
    for key,value in items:
        if key in result: raise ConfigError('Duplicate JSON key')
        result[key]=value
    return result

def _invalid_number(_): raise ConfigError('Non-finite JSON number')

def _finite_float(value):
    number=float(value)
    if not math.isfinite(number): return _invalid_number(value)
    return number

_DECODER=json.JSONDecoder(object_pairs_hook=_pairs,parse_constant=_invalid_number,parse_float=_finite_float)
_ENCODER=json.JSONEncoder(ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',', ':'))

def parse_json(text: str) -> Any:
    try:
        value = _DECODER.decode(text)
        # JSON permits escaped lone surrogates but our UTF-8 artifact format cannot.
        if "\\u" in text or (not text.isascii() and any(0xD800 <= ord(c) <= 0xDFFF for c in text)):
            _check_unicode(value)
        return value
    except RecursionError: raise ConfigError('JSON nesting limit exceeded') from None

def _check_unicode(value: Any) -> None:
    if isinstance(value, str):
        try:
            value.encode('utf-8')
        except UnicodeEncodeError:
            raise ConfigError('JSON contains an isolated Unicode surrogate') from None
    elif isinstance(value, dict):
        for key, item in value.items():
            _check_unicode(key)
            _check_unicode(item)
    elif isinstance(value, list):
        for item in value:
            _check_unicode(item)


def load_json(path: Path, limit: int = 1_000_000) -> Any:
    with path.open('rb') as f: raw = f.read(limit + 1)
    if len(raw) > limit: raise ConfigError('Configuration too large')
    return parse_json(raw.decode('utf-8'))

def integer(value, name, low, high):
    if type(value) is not int or not low <= value <= high: raise ConfigError(f'Invalid {name}: expected integer {low}..{high}')
    return value

def ident(value):
    if not identifier(value): raise ConfigError('Invalid identifier')
    return value

def fields(raw, allowed):
    if not isinstance(raw, dict) or raw.keys() - set(allowed): raise ConfigError('Unexpected configuration fields or invalid object')

@dataclass(frozen=True)
class Limits:
    concurrency: int = 4
    max_records: int = 1_000_000
    max_bytes: int = 128 * 1024 * 1024
    timeout: int = 600
    model_requests: int = 50
    tool_calls: int = 50
    context_chars: int = 32000
    output_tokens: int = 1024
    provider_concurrency: int = 1
    total_records: int = 100_000_000
    total_bytes: int = 8 * 1024**3
    total_tokens: int = 0  # zero disables estimated token reservation
    total_retries: int = 1000
    @classmethod
    def parse(cls, raw):
        fields(raw, cls.__dataclass_fields__)
        bounds = {'concurrency': (1,32), 'max_records': (1,10_000_000), 'max_bytes': (1024,2**31), 'timeout': (1,86400), 'model_requests': (0,10000), 'tool_calls': (0,10000), 'context_chars': (256,1_000_000), 'output_tokens': (1,32768), 'provider_concurrency': (1,32), 'total_records': (1,10**9), 'total_bytes': (1024,2**40), 'total_tokens': (0,10**9), 'total_retries': (0,100000)}
        return cls(**{k:integer(v,k,*bounds[k]) for k,v in raw.items()})

@dataclass(frozen=True)
class Node:
    id: str
    kind: str
    depends_on: tuple[str,...] = ()
    config: dict[str,Any] = field(default_factory=dict)
    retries: int = 0
    timeout: int = 120
    when: dict[str,Any] | None = None
    batch_size: int = 0
    record_errors: str = "stop"
    record_retries: int = 0
    max_failed_records: int = 100
    input_schema: dict | None = None
    output_schema: dict | None = None
    @classmethod
    def parse(cls, raw):
        fields(raw, cls.__dataclass_fields__)
        ident(raw.get('id')); ident(raw.get('kind'))
        deps=raw.get('depends_on',[])
        if not isinstance(deps,(list,tuple)) or len(deps)!=len(set(map(str,deps))): raise ConfigError('Invalid dependencies')
        for dep in deps: ident(dep)
        cfg=raw.get('config',{})
        if not isinstance(cfg,dict): raise ConfigError('Node config must be object')
        when=raw.get('when')
        if when is not None:
            fields(when, ['node','min_records']); ident(when.get('node')); integer(when.get('min_records'), 'min_records',0,10_000_000)
            if when['node'] not in deps: raise ConfigError('Condition must reference a dependency')
        if raw.get('record_errors','stop') not in ('stop','quarantine'): raise ConfigError('Invalid record error policy')
        from .schemas import check_schema
        for key in ('input_schema','output_schema'):
            if raw.get(key) is not None: check_schema(raw[key])
        return cls(raw['id'],raw['kind'],tuple(deps),cfg,integer(raw.get('retries',0),'retries',0,5),integer(raw.get('timeout',120),'timeout',1,86400),when,integer(raw.get('batch_size',0),'batch_size',0,10000),raw.get('record_errors','stop'),integer(raw.get('record_retries',0),'record_retries',0,5),integer(raw.get('max_failed_records',100),'max_failed_records',1,100000),raw.get('input_schema'),raw.get('output_schema'))

@dataclass(frozen=True)
class Pipeline:
    id: str
    nodes: tuple[Node,...]
    version: int = 2
    limits: Limits = field(default_factory=Limits)
    local_only: bool = True
    cache: bool = False
    on_error: str = "stop"
    @classmethod
    def parse(cls, raw):
        fields(raw, cls.__dataclass_fields__); ident(raw.get('id'))
        if type(raw.get('version',2)) is not int or raw.get('version',2)!=2: raise ConfigError('Expected pipeline schema version 2')
        if type(raw.get('local_only',True)) is not bool: raise ConfigError('local_only must be boolean')
        if type(raw.get('cache',False)) is not bool or raw.get('on_error','stop') not in ('stop','continue'): raise ConfigError('Invalid execution policy')
        nodes=raw.get('nodes')
        if not isinstance(nodes,(list,tuple)) or not 1<=len(nodes)<=256: raise ConfigError('Expected 1..256 nodes')
        return cls(raw['id'],tuple(Node.parse(n) for n in nodes),raw.get('version',2),Limits.parse(raw.get('limits',{})),raw.get('local_only',True),raw.get('cache',False),raw.get('on_error','stop'))
    def snapshot(self): return asdict(self)


def load_definition(path: Path) -> Pipeline:
    if path.suffix.lower()=='.toml':
        import tomllib
        with path.open('rb') as f: raw=f.read(1_000_001)
        if len(raw)>1_000_000: raise ConfigError('Configuration too large')
        return Pipeline.parse(tomllib.loads(raw.decode('utf-8')))
    raw = load_json(path)
    if path.name.endswith('.studio.json'):
        # Studio stores the same workflow contract with optional visual coordinates.
        # Execution ignores presentation metadata, never the pipeline itself.
        if not isinstance(raw,dict) or set(raw)!={'pipeline','positions'} or not isinstance(raw['positions'],dict):
            raise ConfigError('Invalid Studio workflow document')
        raw = raw['pipeline']
    return Pipeline.parse(raw)

@dataclass(frozen=True)
class DataEnvelope:
    """Opt-in SDK record envelope. Storage remains streaming JSONL."""
    content_type: str
    record: Any
    source_digest: str | None = None
    source_offset: int | None = None
    schema_id: str | None = None
    def dict(self) -> dict: return asdict(self)

def compose(pipeline: Pipeline, fragment: Pipeline, *, prefix: str, attach: dict[str,str] | None=None) -> Pipeline:
    """Flatten a named reusable fragment into one validated DAG.

    Each attach mapping replaces a fragment input node with an existing node ID.
    The caller still validates and authorises the composed pipeline before execution.
    Fragment-wide limits and policies do not override the parent.
    """
    ident(prefix); attach=attach or {}; raw=pipeline.snapshot(); nodes=list(raw['nodes']); parent_ids={n['id'] for n in nodes}; fragment_ids={n.id:n for n in fragment.nodes}
    for old,new in attach.items():
        if old not in fragment_ids or fragment_ids[old].kind!='input' or new not in parent_ids: raise ConfigError('Invalid fragment attachment')
    mapped={n.id:attach.get(n.id,prefix+'.'+n.id) for n in fragment.nodes}
    for n in fragment.nodes:
        if n.id in attach: continue
        item=asdict(n); item['id']=mapped[n.id]
        if any(x not in mapped for x in n.depends_on): raise ConfigError('Invalid fragment dependency')
        item['depends_on']=[mapped[x] for x in n.depends_on]
        if item['when']: item['when']['node']=mapped[item['when']['node']]
        if item['id'] in parent_ids: raise ConfigError('Composed node ID collision')
        nodes.append(item); parent_ids.add(item['id'])
    raw['nodes']=nodes; return Pipeline.parse(raw)
