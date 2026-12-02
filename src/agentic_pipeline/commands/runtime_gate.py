"""Preserve launcher runtime approval and preflight ordering."""
import sys
from ..contracts import PipelineError
from .output import dump

def check_runtime(root, args, argv):
    cmd = args.cmd
    if cmd is None and not sys.stdin.isatty():
        print('Interactive terminal required. Use agentic.py --help or specify a command.', file=sys.stderr)
        return 2
    from ..runtime_security import report as runtime_report
    if cmd=='runtime-setup':
        from ..bootstrap import plan, install
        info=plan()
        dump(info)
        if args.plan:
            return 0
        approved=args.approve_download or (sys.stdin.isatty() and input('Download and verify this isolated Python runtime? [y/N] ').strip().lower()=='y')
        if not approved:
            print('No download approved. Use --approve-download for noninteractive setup.',file=sys.stderr)
            return 3
        executable=install(approved=True)
        print('Verified interpreter ready: '+str(executable),file=sys.stderr)
        return 0
    # Only the source launcher may switch interpreters. SDK and test calls
    # with an explicit argv retain their original runtime and policy.
    if argv is None and not args.allow_outdated_runtime and not runtime_report()['meets_reviewed_floors']:
        from ..bootstrap import installed, plan, install, relaunch
        candidate=installed()
        if candidate is None and cmd not in ('doctor','audit','sbom','security-check','preflight') and sys.stdin.isatty():
            from ..terminal import Console, runtime_offer
            if runtime_offer(Console(), runtime_report(), plan()):
                candidate=install(approved=True)
            else:
                return 3
        if candidate is not None:
            return relaunch(candidate,sys.argv[1:])
    if cmd=='preflight':
        from ..preflight import preflight
        result=preflight(root,online=args.online)
        dump(result)
        return 0 if result['ready'] else 3
    if cmd=='security-check':
        result=runtime_report()
        dump(result)
        return 0 if result['meets_reviewed_floors'] else 3
    if cmd not in ('doctor','audit','sbom'):
        result=runtime_report()
        if not result['meets_reviewed_floors']:
            if not args.allow_outdated_runtime:
                print('Security preflight blocked execution: run python agentic.py runtime-setup --plan, then runtime-setup to approve installation, or use a reviewed vendor runtime.',file=sys.stderr)
                return 3
            print('WARNING: outdated or unverified runtime; use trusted test data only.',file=sys.stderr)
    if argv is None and cmd in ('gui','init','setup'):
        from ..preflight import inventory, source_scan
        manifests=inventory()
        failed=[c['name'] for c in manifests['checks'] if not c['passed']]
        if failed:
            raise PipelineError('Project manifest checks failed: '+', '.join(failed))
        if source_scan()['findings']:
            raise PipelineError('Source security heuristic flagged a pattern; run preflight and review the code')
        print('Local manifest and source checks passed. Live advisory checks are opt-in: preflight --online.',file=sys.stderr)
    return None
