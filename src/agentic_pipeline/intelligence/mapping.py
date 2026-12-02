"""Explicitly approved declarative transforms. No model output is executed automatically."""
from decimal import Decimal, InvalidOperation
from ..validation_primitives import signed_number
from ..contracts import PipelineError
from .contracts import require

OPERATIONS=frozenset(('identity','strip','integer','decimal','lowercase'))


def compile_mapping(mappings):
    require(isinstance(mappings,list) and 1<=len(mappings)<=256,'Invalid mapping list')
    result=[];targets=set()
    for item in mappings:
        require(isinstance(item,dict) and set(item)=={'source','target','operation'},'Invalid mapping keys')
        source,target,operation=(item[k] for k in ('source','target','operation'))
        require(all(isinstance(k,str) and 1<=len(k)<=128 for k in (source,target)),'Invalid field name')
        require(isinstance(operation,str) and operation in OPERATIONS,'Unsupported operation')
        require(target not in targets,'Duplicate target field');targets.add(target)
        result.append((source,target,operation))
    return tuple(result)


def transform(row,compiled):
    require(isinstance(row,dict),'Mapping requires an object')
    result={}
    for source,target,op in compiled:
        require(source in row,'Missing mapped source field');value=row[source]
        if op in ('strip','lowercase'):
            require(isinstance(value,str),'Text transformation requires text');value=value.strip() if op=='strip' else value.lower()
        elif op=='integer':
            require(type(value) is int or (isinstance(value,str) and len(value)<=100 and signed_number(value,decimal=False)),'Invalid integer')
            value=int(value)
        elif op=='decimal':
            # A string representation avoids binary float rounding and precision loss.
            require(type(value) is int or (isinstance(value,str) and len(value)<=100 and signed_number(value)),'Invalid decimal')
            try: value=format(Decimal(value),'f')
            except InvalidOperation as exc:raise PipelineError('Invalid decimal') from exc
        result[target]=value
    return result
