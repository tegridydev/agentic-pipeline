"""Startup and security review presentation."""
from .. import __version__

def runtime_offer(ui, report, plan):
    ui.heading('Agentic Pipeline  |  Runtime setup', f'v{__version__}')
    for item in report['checks']:
        ui.status(item['name'], 'OK' if item['status'] == 'meets_reviewed_floor' else 'REVIEW', item['current'])
    ui.line('Your runtime does not meet the reviewed security policy.')
    ui.line(f"Install isolated Python {plan['version']} ({plan['platform']} / {plan['architecture']}).")
    for key in ('url', 'sha256', 'location'):
        ui.line(f'{key}: {plan[key]}')
    ui.line('No administrator access or changes to system Python. The archive and native libraries will be verified.')
    return ui.yes('Approve this download')


def local_ready(report, *, development=False):
    return (report['system']['ready']
            and (development or report['system']['security_runtime']['meets_reviewed_floors'])
            and all(row['passed'] for row in report['manifests']['checks'])
            and not report['source_heuristics']['findings']
            and not report['advisories']['findings'])


def show_preflight(ui, report, *, online_only=False):
    ui.heading('System and security checks')
    if not online_only:
        for item in report['system']['checks']:
            state = {'pass': 'OK', 'fail': 'FAIL', 'warning': 'REVIEW', 'optional': 'REVIEW'}[item['status']]
            detail = item['detail'].split(';', 1)[0] if item['name'].startswith('Security:') else item['detail']
            ui.status(item['name'], state, detail)
        for item in report['manifests']['checks']:
            ui.status(item['name'], 'OK' if item['passed'] else 'FAIL')
        findings = report['source_heuristics']['findings']
        ui.status('Source patterns', 'FAIL' if findings else 'OK', f"{report['source_heuristics']['files_scanned']} files checked (heuristic only)")
        for finding in findings[:20]:
            ui.line(f"  {finding['file']}:{finding['line']} {finding['pattern']}")
        ui.line(f"  Python package inventory: {len(report['installed_distributions'])} installed distributions")
        ui.line(f"  uv: {report['uv']['current'] or 'not installed'}")
    osv = report['advisories']
    state = ('FAIL' if osv['findings'] else 'SKIP' if not report['online_requested'] else
             'OK' if report['dependency_coverage_complete'] else 'PARTIAL')
    ui.status('Live advisories', state, osv['status'])
    for finding in osv['findings'][:20]:
        ui.line(f"  {finding['name']} {finding['version']}: {finding['id']}")
    if report['online_requested']:
        ui.line('  Advisory coverage: ' + ('complete for inventoried packages' if report['dependency_coverage_complete'] else 'incomplete'))
        for reason in report.get('coverage_reasons',[]):
            ui.line('  Coverage: '+reason)
        for row in report['freshness']:
            ui.line(f"  {row['name']}: {row['current']} / {row.get('latest', 'unknown')} ({row['status']})")
    for warning in report['warnings']:
        ui.line('  Note: ' + warning)
    ui.line('These checks are not a security certification.')
