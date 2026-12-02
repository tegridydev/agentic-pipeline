"""Assemble authored CSS in its original cascade order; no dependencies."""
from pathlib import Path
import argparse

ROOT = Path(__file__).resolve().parents[1]
ORDER = ('theme', 'base', 'shell', 'views', 'studio', 'responsive', 'feedback')


def assembled():
    return b''.join((ROOT / 'frontend/styles' / f'{name}.css').read_bytes() for name in ORDER)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    target = ROOT / 'src/agentic_pipeline/web/style.css'
    if args.check:
        return 0 if target.read_bytes() == assembled() else 3
    target.write_bytes(assembled())
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
