"""Structural validators shared by trusted configuration and boundary checks."""
from string import ascii_letters, digits


def ascii_digits(value: str) -> bool:
    return isinstance(value, str) and bool(value) and all(c in digits for c in value)


def hex_digest(value: object, length: int = 64) -> bool:
    return isinstance(value, str) and len(value) == length and all(c in "0123456789abcdef" for c in value)


def identifier(value: object, *, initial: str = ascii_letters,
               alphabet: str = ascii_letters + digits + "_.-", maximum: int = 64) -> bool:
    return isinstance(value, str) and 0 < len(value) <= maximum and value[0] in initial and all(c in alphabet for c in value)


def sql_identifier(value: object, maximum: int = 64) -> bool:
    return identifier(value, initial=ascii_letters + "_", alphabet=ascii_letters + digits + "_", maximum=maximum)


def job_name(value: object) -> bool:
    alphabet = ascii_letters + digits + "_-"
    return identifier(value, initial=alphabet, alphabet=alphabet)


def signed_number(value: str, *, decimal: bool = True) -> bool:
    """Recognise only unambiguous ASCII signed integers or fixed-point decimals."""
    if not isinstance(value, str) or not value:
        return False
    body = value[1:] if value[0] in "+-" else value
    pieces = body.split(".") if decimal else [body]
    return len(pieces) <= 2 and all(ascii_digits(piece) for piece in pieces)


def version_tuple(value: str) -> tuple[int, int, int] | None:
    parts = value.split(".") if isinstance(value, str) else []
    if len(parts) != 3 or any(not ascii_digits(part) or len(part) > 9 for part in parts):
        return None
    return int(parts[0]), int(parts[1]), int(parts[2])


def utc_clock(value: object) -> bool:
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        return False
    hour, minute = value.split(":")
    return ascii_digits(hour) and ascii_digits(minute) and int(hour) < 24 and int(minute) < 60


def reserved_path_component(part: str) -> bool:
    stem = part.partition(".")[0].upper()
    return stem in {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} or (
        len(stem) == 4 and stem[:3] in {"COM", "LPT"} and stem[3] in "123456789¹²³"
    )


def word_tokens(value: str) -> list[str]:
    """Shared Unicode lexical tokenizer; no user-controlled regex grammar."""
    import re
    return re.findall(r'\w+', value)


def package_name(value: str) -> str:
    """Canonical distribution name per the Python packaging normalization rules."""
    result = []
    for char in value.lower():
        if char in '-_.':
            if not result or result[-1] != '-': result.append('-')
        else: result.append(char)
    return ''.join(result)
