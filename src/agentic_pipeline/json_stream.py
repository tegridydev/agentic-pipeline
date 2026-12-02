"""Incremental top-level JSON array reader using the existing strict decoder.

Only the current record and read-ahead buffer are materialised. A non-array
JSON document is still one logical record. Artifact publication remains atomic.
"""
from __future__ import annotations
import json
from typing import Iterator, TextIO, Any
from .contracts import _DECODER, _check_unicode, parse_json, ConfigError, BudgetError


def records(stream: TextIO, *, max_chars: int, chunk_size: int = 65536) -> Iterator[Any]:
    buffer = ''
    pos = 0
    eof = False
    total = 0
    whitespace = ' \r\n\t'

    def read_more(size: int = chunk_size) -> None:
        nonlocal buffer, pos, eof, total
        if eof:
            return
        block = stream.read(min(size, max_chars-total+1))
        total += len(block)
        if total > max_chars:
            raise BudgetError('JSON input exceeds configured limit')
        eof = not block
        buffer = buffer[pos:] + block
        pos = 0

    def skip_space() -> None:
        nonlocal pos
        while True:
            while pos < len(buffer) and buffer[pos] in whitespace:
                pos += 1
            if pos < len(buffer) or eof:
                return
            read_more()

    def finish() -> None:
        skip_space()
        if pos < len(buffer):
            raise ConfigError('Unexpected data after JSON array')

    skip_space()
    if pos == len(buffer):
        raise ConfigError('Empty JSON input')
    if buffer[pos] != '[':
        # Existing object/scalar semantics, with the same strict key/number checks.
        prefix = buffer[pos:]
        tail = stream.read(max_chars-total+1)
        if total+len(tail)>max_chars:
            raise BudgetError('JSON input exceeds configured limit')
        yield parse_json(prefix+tail)
        return
    pos += 1
    skip_space()
    if pos < len(buffer) and buffer[pos] == ']':
        pos += 1
        finish()
        return
    while True:
        skip_space()
        if pos == len(buffer) or buffer[pos] == ']':
            raise ConfigError('Incomplete JSON array or trailing comma')
        # A partial numeric token may decode successfully before its exponent or
        # fractional suffix arrives. Require a delimiter before accepting it.
        size = chunk_size
        while True:
            try:
                value, end = _DECODER.raw_decode(buffer,pos)
                if end < len(buffer) and buffer[end] in whitespace+',]':
                    break
                if eof:
                    raise ConfigError('Missing JSON array delimiter')
                # A closing string/object followed by a non-delimiter is invalid,
                # whereas a number can be incomplete at a read boundary.
                if end < len(buffer) and not (type(value) in (int,float) and buffer[end:] in ('.','e','E','e+','e-','E+','E-')):
                    raise ConfigError('Invalid JSON array delimiter')
            except json.JSONDecodeError as exc:
                if eof:
                    raise ConfigError('Malformed JSON array record') from exc
            except RecursionError:
                raise ConfigError('JSON nesting limit exceeded') from None
            read_more(size)
            size = min(size*2, max_chars+1)
        if "\\u" in buffer[pos:end]:
            _check_unicode(value)
        pos = end
        skip_space()
        if pos == len(buffer) or buffer[pos] not in ',]':
            raise ConfigError('Missing JSON array delimiter')
        delimiter = buffer[pos]
        pos += 1
        yield value
        if delimiter == ']':
            finish()
            return
