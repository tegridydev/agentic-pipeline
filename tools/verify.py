"""Manual, offline-first verification of the real Agentic Pipeline checkout.

No dependencies or models are installed. Reports distinguish failed checks from
blocked or unexecuted acceptance gates. Developer tests use synthetic data;
they cannot substitute for normal startup on a reviewed native runtime.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from statistics import median

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from agentic_pipeline import __version__
from agentic_pipeline.runtime_security import report as runtime_report
from agentic_pipeline.preflight import inventory,source_scan
from agentic_pipeline.asset_integrity import check_assets
from build_release import source_files
from publication_check import check as publication_check


def record(status, **details): return {'status':status, **details}


def command(args, *, timeout=180, parse=False, cwd=ROOT):
    start=time.perf_counter()
    try:
        result=subprocess.run(args,cwd=cwd,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=timeout)
    except FileNotFoundError: return record('blocked',reason='Required developer executable unavailable')
    except subprocess.TimeoutExpired: return record('failed',reason='Verification command timed out',seconds=round(time.perf_counter()-start,3))
    row=record('passed' if result.returncode==0 else 'failed',exit_code=result.returncode,seconds=round(time.perf_counter()-start,3))
    if parse:
        try: row['result']=json.loads(result.stdout)
        except ValueError: row.update(status='failed',reason='Command did not return valid JSON')
    else: row['output']=result.stdout[-6000:]
    if result.returncode: row['stderr']=result.stderr[-3000:]
    return row


def pytest(files=()):
    from importlib.util import find_spec
    if find_spec('pytest') is None: return record('blocked',reason='Developer-provided pytest is required')
    return command([sys.executable,'-m','pytest','-q',*files],timeout=300)


def frontend():
    node=shutil.which('node');tsc=shutil.which('tsc')
    graph=command([node,'--test',*map(str,sorted((ROOT/'frontend/tests').glob('*.test.mjs')))]) if node else record('blocked',reason='Node unavailable')
    types=command([tsc,'--noEmit','-p','frontend/tsconfig.json']) if tsc else record('blocked',reason='TypeScript compiler unavailable')
    pin=json.loads((ROOT/'frontend/package.json').read_text())['devDependencies']['typescript']
    actual=command([tsc,'--version']).get('output','').strip().removeprefix('Version ') if tsc else None
    lock=inventory()['npm_lock']; lock_verified=lock.startswith('present;')
    reviewed=actual==pin and lock_verified
    provenance=record('blocked',reason='Reviewed compiler, verified lockfile and clean reproducible rebuild required',compiler=actual,required=pin,lock=lock)
    if reviewed:
        # No package install: compare two clean compilations to shipped JS.
        with tempfile.TemporaryDirectory(prefix='agentic-build-') as tmp:
            outputs=[]
            for i in range(2):
                out=Path(tmp)/str(i)
                build=command([tsc,'-p','frontend/tsconfig.json','--outDir',str(out)])
                if build['status']!='passed': provenance=build; break
                outputs.append({p.relative_to(out).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.rglob('*.js'))})
            else:
                shipped={p.relative_to(ROOT/'src/agentic_pipeline/web').as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'src/agentic_pipeline/web').rglob('*.js'))}
                provenance=record('passed' if outputs[0]==outputs[1]==shipped else 'failed',compiler=actual,lock=lock,clean_build_hashes=outputs)
    return {'graph':graph,'types':types,'styles':command([sys.executable,'tools/build_styles.py','--check']),'build_provenance':provenance}


def benchmarks(sizes, repeats):
    results=[]
    for size in sizes:
        samples=[]
        for _ in range(repeats):
            result=command([sys.executable,'benchmarks/run.py','--records',str(size)],timeout=650,parse=True)
            if result['status']!='passed': return record('failed',size=size,detail=result)
            samples.append(result['result'])
        seconds=median(s['seconds'] for s in samples)
        results.append({'records':size,'median_seconds':seconds,'records_per_second':round(size/seconds,2) if seconds>0 else None,'samples':samples})
    return record('passed',results=results,notes='Fresh processes; peak RSS includes interpreter and engine; Windows RSS may be unavailable. No GPU/model metrics.')


def real_inference(root, model, limit):
    if not model: return record('blocked',reason='Specify --model and --workspace with an existing local model configuration')
    if not runtime_report()['meets_reviewed_floors']: return record('blocked',reason='Real inference requires reviewed native runtime; no development bypass')
    # Existing CLI enforces model policy and rejects external benchmark providers.
    return command([sys.executable,str(ROOT/'agentic.py'),'--root',str(root),'local-ai','benchmark',model,'--limit',str(limit)],parse=True,timeout=1800)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    mode=p.add_mutually_exclusive_group();
    for name in ('quick','full','security','examples','benchmark','inference','release'):mode.add_argument('--'+name,action='store_const',const=name,dest='mode')
    p.add_argument('--report',type=Path,help='Write JSON report to a new file');p.add_argument('--workspace',type=Path,default=ROOT);p.add_argument('--model');p.add_argument('--model-limit',type=int,default=20);p.add_argument('--records',type=int,default=100000);p.add_argument('--repeats',type=int,default=3); args=p.parse_args()
    if not 1<=args.records<=100000 or not 1<=args.repeats<=10 or not 1<=args.model_limit<=320:p.error('Invalid benchmark limits')
    if not __debug__:p.error('Run verification without Python optimisation')
    selected=args.mode or 'quick'; checks={}
    if selected in ('quick','full','release'):
        checks['regression']=pytest() if selected!='quick' else pytest(['tests/test_contracts_and_sdk.py','tests/test_execution_recovery.py','tests/test_phase12.py','tests/test_phase3.py','tests/test_phase3_serialisation.py','tests/test_phase3_dedup_sizing.py','tests/test_specialised_templates.py','tests/test_advanced_workflows.py','tests/test_intelligence.py','tests/test_intelligence_adapters.py','tests/test_modularity.py','tests/test_studio_modularity.py','tests/test_publication.py','tests/test_audit_remediation.py','tests/test_prompting.py'])
        checks['frontend']=frontend()
        publication=publication_check(ROOT)
        checks['publication']=record('passed' if publication['passed'] else 'failed',result=publication)
        manifest=inventory(); scan=source_scan(); assets=check_assets(ROOT/'src/agentic_pipeline/web')
        checks['source_and_inventory']=record('passed' if all(c['passed'] for c in manifest['checks']) and not scan['findings'] and assets['passed'] else 'failed',inventory=manifest,source_scan=scan,assets=assets)
    if selected in ('security','full','release'):
        checks['security']=pytest(['tests/test_adversarial_security.py','tests/test_security_boundaries.py','tests/test_runtime_setup.py','tests/test_phase12.py','tests/test_phase3.py','tests/test_phase3_serialisation.py','tests/test_modularity.py','tests/test_studio_modularity.py','tests/test_publication.py','tests/test_audit_remediation.py','tests/test_prompting.py'])
    if selected in ('quick','full','examples','release'):
        checks['examples']=command([sys.executable,'examples/reference/runner.py','--records',str(1000 if selected=='quick' else args.records)],parse=True,timeout=180)
    if selected in ('full','benchmark','release'):
        checks['benchmarks']=benchmarks(sorted({1000,10000,args.records}),args.repeats)
        checks['processor_benchmarks']=command([sys.executable,'benchmarks/processors.py','--records',str(args.records),'--repeats',str(args.repeats)],parse=True,timeout=180)
    if selected in ('inference','release'):
        checks['inference']=real_inference(args.workspace.resolve(),args.model,args.model_limit)
    native=runtime_report()
    checks['native_runtime_policy']=record('passed' if native['meets_reviewed_floors'] else 'blocked',result=native)
    gates={
        'native_platform_acceptance':record('not_run',reason='Actual native install and restart evidence required per supported platform'),
        'live_browser_acceptance':record('not_run',reason='Actual live browser HTTP/CSP interactions not certified by graph or server tests'),
        'live_advisory_review':record('not_run',reason='Fresh package, native library and OS advisory review is manual and opt-in'),
        'os_offline_inference':record('not_run',reason='Python network guard is not OS-level network isolation'),
        'onboarding_acceptance':record('not_run',reason='Actual clean installation and first-run timing required'),
    }
    # Optional dev tools are not silently counted as passes. For normal test modes
    # only the requested test checks are mandatory; release is intentionally fail-closed.
    def statuses(value):
        if 'status' in value: return [value['status']]
        return [s for v in value.values() for s in statuses(v)]
    all_checks=[s for name,v in checks.items() if name!='native_runtime_policy' for s in statuses(v)]
    required=[s for name,v in checks.items() if name not in ('native_runtime_policy','frontend') for s in statuses(v)]
    if 'frontend' in checks: required += [checks['frontend'][k]['status'] for k in ('graph','types','styles')]
    release_ready=selected=='release' and all(s=='passed' for s in all_checks) and checks['native_runtime_policy']['status']=='passed' and all(g['status']=='passed' for g in gates.values())
    source_receipt=hashlib.sha256()
    for rel,path in source_files(ROOT):
        source_receipt.update(rel.as_posix().encode('utf-8')+b'\0'+hashlib.sha256(path.read_bytes()).digest())
    report={'schema_version':1,'checkout_sha256':source_receipt.hexdigest(),'project_version':__version__,'mode':selected,'timestamp_utc':datetime.now(timezone.utc).isoformat(),'environment':{'platform':platform.platform(),'machine':platform.machine(),'python':platform.python_version(),'sqlite':sqlite3.sqlite_version},'checks':checks,'acceptance_gates':gates,'release_ready':release_ready}
    output=json.dumps(report,indent=2,ensure_ascii=True)+'\n'
    if args.report:
        with args.report.open('x',encoding='utf-8') as f:f.write(output)
    print(output,end='')
    return 0 if (release_ready if selected=='release' else all(s=='passed' for s in required)) else 3

if __name__=='__main__':raise SystemExit(main())
