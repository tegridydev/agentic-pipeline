"""Fixed inventory of public Studio assets; never serve arbitrary workspace paths."""
from pathlib import Path
from ..asset_integrity import REQUIRED

ASSETS = Path(__file__).resolve().parents[1] / 'web'
MAX_BODY = 2 * 1024**2
ASSET_FILES = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/style.css': ('style.css', 'text/css; charset=utf-8'),
    '/favicon.svg': ('favicon.svg', 'image/svg+xml'),
    '/favicon.ico': ('favicon.svg', 'image/svg+xml'),
    **{'/' + name: (name, 'text/javascript; charset=utf-8') for name in sorted(REQUIRED) if name.endswith('.js')},
}
