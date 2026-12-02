"""Stable processor API; implementations are organised under processing/."""
from .processing.formats import FORMATS, OUTPUTS, format_of, hash_file, input_files
from .processing.inputs import ingest
from .processing.transforms import normalise_record, transform
from .processing.validation import EXTRA_PROCESSORS, validate_extra
from .processing.extended import extra_transform
from .processing.outputs import export, _write_export
from .processing.joins import join_records

__all__ = [
    'FORMATS', 'OUTPUTS', 'format_of', 'hash_file', 'input_files', 'ingest',
    'normalise_record', 'transform', 'EXTRA_PROCESSORS', 'validate_extra',
    'extra_transform', 'export', 'join_records',
]
