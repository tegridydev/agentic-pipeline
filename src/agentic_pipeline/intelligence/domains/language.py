"""Localisation: protect structural tokens independently of linguistic judgement."""
from collections import Counter
from string import ascii_letters, digits
from ..contracts import Spec, ID, SOURCE, obj, text, require


def structural_tokens(value: str) -> list[str]:
    """Scan supported braces, literal tags and printf tokens."""
    result = []
    i = 0
    while i < len(value):
        start = i
        char = value[i]
        if char == '{':
            double = value.startswith('{{', i)
            opening, closing = ('{{', '}}') if double else ('{', '}')
            end = value.find(closing, i + len(opening))
            require(end >= 0, 'Unclosed localisation placeholder')
            body = value[i + len(opening):end]
            require(bool(body) and not any(c in body for c in '{}'), 'Unsupported localisation placeholder')
            if not double:
                require(all(c in digits for c in body) or (body[0] in ascii_letters + '_' and all(c.isalnum() or c in '_.' for c in body)), 'Unsupported localisation placeholder')
            i = end + len(closing)
        elif char == '<':
            j = i + 1
            if j < len(value) and value[j] == '/': j += 1
            require(j < len(value) and value[j] in ascii_letters, 'Unsupported localisation markup')
            quote = None
            while j < len(value):
                c = value[j]
                if quote:
                    if c == quote: quote = None
                elif c in ('"', "'"): quote = c
                elif c == '>': break
                elif c == '<': require(False, 'Unsupported localisation markup')
                j += 1
            require(j < len(value) and not quote, 'Unclosed localisation markup')
            i = j + 1
        elif char == '%':
            j = i + 1
            if j < len(value) and value[j] == '%': i = j + 1
            else:
                k = j
                while k < len(value) and value[k] in digits: k += 1
                if k > j and k < len(value) and value[k] == '$': j = k + 1
                while j < len(value) and value[j] in '#0-+': j += 1
                while j < len(value) and value[j] in digits: j += 1
                if j < len(value) and value[j] == '.':
                    j += 1
                    while j < len(value) and value[j] in digits: j += 1
                if j < len(value) and value[j] in 'sdifouxXeEgGc': i = j + 1
                else: i += 1; continue
        else:
            require(char not in '}>', 'Unsupported localisation placeholder or markup syntax')
            i += 1
            continue
        result.append(value[start:i])
    return result


def tokens(value: str) -> Counter:
    return Counter(structural_tokens(value))


def ordered_tokens(value: str) -> list[str]:
    return [x for x in structural_tokens(value) if x.startswith('<') or (x.startswith('%') and '$' not in x and x != '%%')]


def check(source, candidate):
    validate_syntax(source['segment']); validate_syntax(candidate['translation'])
    require(tokens(source['segment']) == tokens(candidate['translation']), 'Localisation structural tokens differ')
    # Tag sequence must also be preserved; variable reordering is permitted.
    require(ordered_tokens(source['segment']) ==
            ordered_tokens(candidate['translation']), 'Markup sequence changed')
    require(candidate['locale'] == source['locale'] and candidate['resource_key'] == source['resource_key'], 'Localisation key or locale changed')


SPEC = Spec('multilingual-localisation', 'Multilingual localisation',
    obj(case_id=ID, resource_key=text(160), locale=text(32), segment=SOURCE, context=text(1000, 0), glossary=text(1000, 0)),
    obj(case_id=ID, resource_key=text(160), locale=text(32), translation=text(6000)),
    'Translate segment into the target locale for the specified audience and context. Preserve meaning, tone, quantities and intentional ambiguity; follow the glossary when compatible with the source. Copy case_id, resource_key and locale exactly. Preserve every structural token verbatim, including tags, format specifiers and placeholders; preserve markup order and unnumbered printf order. Do not translate identifiers or add explanatory notes to the translation. Example: with locale fr, Open {file}. becomes Ouvrir {file}.',
    'Check semantic equivalence, omissions, natural phrasing, terminology and the supplied context. Check placeholder multiplicity and formatting order. Reject changes that alter meaning or structural tokens; request revision for correctable fluency or terminology issues.', check,
    dict(case_id='L-001', resource_key='welcome', locale='fr', segment='Welcome, {name}.', context='Game menu', glossary=''),
    dict(case_id='L-001', resource_key='welcome', locale='fr', translation='Bienvenue, {name}.'))


def validate_syntax(value):
    """Fail closed on unsupported brace/markup grammars rather than pretend to preserve them."""
    structural_tokens(value)
