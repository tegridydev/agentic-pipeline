"""Interactive startup, approval and session lifecycle."""
from .. import __version__
from .console import Console
from .checks import local_ready, show_preflight
from .session import Session

def start(root, *, development=False):
    """Startup is local by default. Live auditing and downloads need consent."""
    from ..preflight import preflight
    from ..setup import initialise
    ui = Console()
    ui.heading('Agentic Pipeline', f'v{__version__}  |  Local data and AI workflows')
    ui.line('Checking your system, configuration, packages and source ...')
    report = preflight(root)
    show_preflight(ui, report)
    if not local_ready(report, development=development):
        ui.line('Setup blocked. Fix the failed checks above and run agentic.py again.')
        return 3
    if ui.yes('Check live vulnerabilities and latest versions? Sends package names and versions only'):
        ui.line('Querying public advisory and release services ...')
        online = preflight(root, online=True)
        show_preflight(ui, online, online_only=local_ready(online, development=development))
        if not local_ready(online, development=development):
            ui.line('Setup blocked by security or system findings. Review before continuing.')
            return 3
        if not online['dependency_coverage_complete'] and not ui.yes('Online coverage incomplete. Continue with local checks only'):
            return 3
        report = online
    else:
        ui.line('Offline checks only. Live vulnerabilities have not been cleared.')
    setup = initialise(root)
    ui.status('Workspace', 'OK', 'Created ' + ', '.join(setup['created']) if setup['created'] else 'Existing configuration retained')
    if development:
        ui.line('DEVELOPMENT ONLY: outdated runtime override active. Use synthetic data only.')
    session = Session(root, ui, report, development=development)
    try:
        return session.run()
    finally:
        session.close()
