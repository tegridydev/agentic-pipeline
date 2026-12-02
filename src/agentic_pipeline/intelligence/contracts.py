"""Shared, deliberately small contracts for evidence-based intelligence templates."""
from dataclasses import dataclass
from typing import Callable
from ..contracts import PipelineError


def text(maximum=1000, minimum=1):
    return {'type': 'string', 'minLength': minimum, 'maxLength': maximum}


def obj(**fields):
    return {'type': 'object', 'properties': fields, 'required': list(fields), 'additionalProperties': False}


def enum(*values):
    return {'type': 'string', 'enum': list(values)}


def array(items, maximum=10, minimum=0):
    return {'type': 'array', 'items': items, 'minItems': minimum, 'maxItems': maximum}


def require(condition, message):
    if not condition:
        raise PipelineError(message)


def quote(value, source, *, empty=False, minimum=1):
    require((empty and value == '') or (len(value.strip())>=minimum and value in source), 'Evidence excerpt is not in its source or is too short')


def evidence(value, source, *, empty=False):
    quote(value, source, empty=empty, minimum=12)


ID = text(80)
SOURCE = text(6000)
REVIEW = obj(case_id=ID, verdict=enum('pass', 'revise', 'reject'), rationale=text(500))


@dataclass(frozen=True)
class Spec:
    name: str
    title: str
    input_schema: dict
    output_schema: dict
    objective: str
    review: str
    check: Callable[[dict, dict], None]
    sample: dict
    expected: dict

    def validate_evidence(self, source, candidate):
        require(source['case_id'] == candidate['case_id'], 'Candidate ID mismatch')
        self.check(source, candidate)
