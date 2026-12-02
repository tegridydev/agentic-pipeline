"""Explicit, fail-closed JSON Schema subset (not a complete JSON Schema implementation)."""
from .contracts import ConfigError, PipelineError, canonical
import math
import operator
TYPES={'object','array','string','integer','number','boolean','null'}
KEYS={'type','properties','required','additionalProperties','items','enum','minLength','maxLength','minimum','maximum','minItems','maxItems','uniqueItems','minProperties','maxProperties','const','exclusiveMinimum','exclusiveMaximum'}
def check_schema(s,depth=0):
    if depth>24 or not isinstance(s,dict) or s.keys()-KEYS or s.get('type') not in TYPES: raise ConfigError('Unsupported schema keyword or type')
    t=s['type']; allowed={'type','enum','const'}|({'properties','required','additionalProperties','minProperties','maxProperties'} if t=='object' else {'items','minItems','maxItems','uniqueItems'} if t=='array' else {'minLength','maxLength'} if t=='string' else {'minimum','maximum','exclusiveMinimum','exclusiveMaximum'} if t in ('integer','number') else set())
    if s.keys()-allowed: raise ConfigError('Schema keyword incompatible with type')
    if 'enum' in s and (not isinstance(s['enum'],list) or not s['enum']): raise ConfigError('Invalid enum')
    if t=='object':
        p=s.get('properties',{}); r=s.get('required',[])
        if not isinstance(p,dict) or not isinstance(r,list) or any(not isinstance(x,str) or x not in p for x in r) or type(s.get('additionalProperties',True)) is not bool: raise ConfigError('Invalid object schema')
        for x in p.values(): check_schema(x,depth+1)
    if 'uniqueItems' in s and type(s['uniqueItems']) is not bool: raise ConfigError('Invalid uniqueItems')
    if 'items' in s: check_schema(s['items'],depth+1)
    for k in ('minLength','maxLength','minItems','maxItems','minProperties','maxProperties'):
        if k in s and (type(s[k]) is not int or s[k]<0): raise ConfigError('Invalid length bound')
    for k in ('minimum','maximum','exclusiveMinimum','exclusiveMaximum'):
        if k in s and (type(s[k]) not in (int,float) or not math.isfinite(s[k])): raise ConfigError('Invalid numeric bound')
    for a,b in [('minimum','maximum'),('minLength','maxLength'),('minItems','maxItems'),('minProperties','maxProperties')]:
        if a in s and b in s and s[a]>s[b]: raise ConfigError('Reversed schema bounds')

_CONTAINERS={'object':dict,'array':list,'string':str}
_BOUNDS={
    **{k:(operator.ge,len) for k in ('minLength','minItems','minProperties')},
    **{k:(operator.le,len) for k in ('maxLength','maxItems','maxProperties')},
    'exclusiveMinimum':(operator.gt,lambda v:v),'exclusiveMaximum':(operator.lt,lambda v:v),
    'minimum':(operator.ge,lambda v:v),'maximum':(operator.le,lambda v:v),
}

def validate(v,s):
    t=s['type']
    if t=='number': ok=type(v) is int or (type(v) is float and math.isfinite(v))
    elif t=='integer': ok=type(v) is int
    elif t=='boolean': ok=type(v) is bool
    elif t=='null': ok=v is None
    else: ok=isinstance(v,_CONTAINERS[t])
    if not ok: raise PipelineError('Schema type mismatch')
    if 'const' in s and canonical(v)!=canonical(s['const']): raise PipelineError('Schema const mismatch')
    if s.get('uniqueItems') and len(set(map(canonical,v)))!=len(v): raise PipelineError('Duplicate array item')
    if 'enum' in s and canonical(v) not in [canonical(x) for x in s['enum']]: raise PipelineError('Schema enum mismatch')
    if t=='object':
        props=s.get('properties',{})
        if any(k not in v for k in s.get('required',[])): raise PipelineError('Required field missing')
        if not s.get('additionalProperties',True) and v.keys()-props.keys(): raise PipelineError('Unexpected output fields')
        for k in v.keys() & props.keys(): validate(v[k],props[k])
    elif t=='array' and 'items' in s:
        for item in v: validate(item,s['items'])
    for k in s.keys() & _BOUNDS.keys():
        op,measure=_BOUNDS[k]
        if not op(measure(v),s[k]): raise PipelineError('Schema bound violated')
