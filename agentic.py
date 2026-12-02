"""Single source checkout entry point. No third party runtime packages."""
import sys
from pathlib import Path


def main():
    if sys.version_info < (3, 12):
        print('Agentic Pipeline needs Python 3.12 or newer to start. Install a supported Python and try again.', file=sys.stderr)
        return 2
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))
    from agentic_pipeline.cli import main as dispatch
    return dispatch()


if __name__ == '__main__':
    raise SystemExit(main())
