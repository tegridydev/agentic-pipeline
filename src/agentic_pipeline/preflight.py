"""Explicit security and dependency inventory, with optional public registry checks.

Freshness, known advisories, native policy and source heuristics are separate
signals. No version lookup or scan is allowed to install or execute a package.
"""
from __future__ import annotations
from .validation_primitives import package_name
import ast
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib
import urllib.request
from urllib.parse import quote

from . import __version__
from .audit import audit
from .validation_primitives import version_tuple
from .contracts import ConfigError, parse_json
from .providers import NoRedirect
from .setup import health
from .bootstrap import CHECKOUT, RELEASE as PYTHON_BUILD_RELEASE
from .managed_ai import VERSION as OLLAMA_VERSION

# Reviewed candidates, not automatically installed or compatibility certified.
OPTIONAL = {'psycopg':'3.3.9', 'redis':'8.2.0'}
UV_FLOOR = '0.13.10'


def _name(name):
    return package_name(name)


def _read(path, limit=8*1024**2):
    with path.open('rb') as stream:
        raw = stream.read(limit+1)
    if len(raw)>limit: raise ConfigError('Manifest exceeds size limit')
    return raw


def inventory(checkout=CHECKOUT):
    project = tomllib.loads(_read(checkout/'pyproject.toml').decode())
    lock = tomllib.loads(_read(checkout/'uv.lock').decode())
    frontend = parse_json(_read(checkout/'frontend/package.json').decode())
    packages = lock.get('package',[])
    checks = [
        {'name':'Python runtime graph', 'passed':project['project'].get('dependencies')==[] and not project['project'].get('optional-dependencies') and not project.get('dependency-groups')},
        {'name':'uv lock consistency', 'passed':len(packages)==1 and packages[0].get('name')=='agentic-pipeline' and packages[0].get('version')==project['project']['version']==__version__ and packages[0].get('source')=={'virtual':'.'} and not packages[0].get('dependencies') and not packages[0].get('optional-dependencies') and not packages[0].get('dev-dependencies')},
        {'name':'Frontend runtime graph', 'passed':not frontend.get('dependencies') and not frontend.get('optionalDependencies') and not frontend.get('peerDependencies')},
        {'name':'Frontend release version', 'passed':frontend.get('version')==__version__},
    ]
    rows = [{'ecosystem':'PyPI','name':name,'version':version,'scope':'optional reviewed candidate'} for name,version in OPTIONAL.items()]
    direct = frontend.get('devDependencies',{})
    for name,version in direct.items():
        pinned = version_tuple(version) is not None
        checks.append({'name':'Exact development pin: '+name,'passed':pinned})
        if pinned: rows.append({'ecosystem':'npm','name':name,'version':version,'scope':'development direct'})
    lock_path = checkout/'frontend/package-lock.json'
    lock_state = 'missing; transitive development packages not resolved'
    if lock_path.is_file():
        npm = parse_json(_read(lock_path).decode())
        entries = npm.get('packages',{})
        root = entries.get('',{})
        valid = npm.get('lockfileVersion') in (2,3) and root.get('devDependencies',{})==direct and not root.get('dependencies')
        for location, package in entries.items():
            if not location: continue
            name = package.get('name',location.rsplit('node_modules/',1)[-1]); version=package.get('version')
            if not isinstance(version,str) or not package.get('integrity') or package.get('link'):
                valid=False; continue
            rows.append({'ecosystem':'npm','name':name,'version':version,'scope':'development locked'})
        for name, version in direct.items():
            if entries.get('node_modules/'+name,{}).get('version') != version: valid=False
        checks.append({'name':'npm lock consistency and integrity fields','passed':valid})
        lock_state = 'present; lock metadata inspected, archives not verified' if valid else 'invalid or incomplete'
    return {'checks':checks,'components':rows,'npm_lock':lock_state}


def source_scan(checkout=CHECKOUT):
    """Small local AST heuristic, not SAST or proof of safety."""
    findings=[]; count=0
    paths = list((checkout/'src/agentic_pipeline').rglob('*.py'))
    if (checkout/'agentic.py').is_file(): paths.append(checkout/'agentic.py')
    for path in sorted(paths):
        count+=1
        try:
            tree=ast.parse(_read(path).decode('utf-8'),filename=path.name)
        except SyntaxError as exc:
            findings.append({'file':path.relative_to(checkout).as_posix(),'line':exc.lineno,'pattern':'invalid Python syntax'}); continue
        for node in ast.walk(tree):
            if not isinstance(node,ast.Call): continue
            fn=node.func
            label=fn.id if isinstance(fn,ast.Name) else fn.value.id+'.'+fn.attr if isinstance(fn,ast.Attribute) and isinstance(fn.value,ast.Name) else ''
            shell=any(k.arg=='shell' and isinstance(k.value,ast.Constant) and k.value.value is True for k in node.keywords)
            if label in {'eval','exec','os.system','pickle.load','pickle.loads','marshal.loads','yaml.unsafe_load'} or shell:
                findings.append({'file':path.relative_to(checkout).as_posix(),'line':node.lineno,'pattern':label or 'shell=True'})
    return {'files_scanned':count,'findings':findings,'limitations':'Literal AST patterns only; aliases, dynamic calls, frontend and logic vulnerabilities require further review.'}


def _json(url, payload=None):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    request=urllib.request.Request(url,data=json.dumps(payload).encode() if payload is not None else None,
                                   headers={'Content-Type':'application/json','Accept':'application/json','User-Agent':'AgenticPipeline/'+__version__})
    with opener.open(request,timeout=10) as response:
        raw=response.read(4_000_001)
    if len(raw)>4_000_000: raise ConfigError('Oversized registry response')
    return parse_json(raw.decode('utf-8'))


def advisory_scan(components):
    unique={(r['ecosystem'],r['name'],r['version']) for r in components}
    records=sorted(unique)
    findings=[]; checked=0
    try:
        for start in range(0,len(records),100):
            batch=records[start:start+100]
            doc=_json('https://api.osv.dev/v1/querybatch', {'queries':[{'package':{'ecosystem':e,'name':n},'version':v} for e,n,v in batch]})
            rows=doc['results']
            if not isinstance(rows,list) or len(rows)!=len(batch): raise ConfigError('Incomplete OSV response')
            for (e,n,v),row in zip(batch,rows):
                if not isinstance(row,dict) or set(row)-{'vulns','next_page_token'} or row.get('next_page_token'): raise ConfigError('Invalid or paginated OSV response')
                vulns=row.get('vulns',[])
                if not isinstance(vulns,list) or any(not isinstance(x,dict) or not isinstance(x.get('id'),str) or not x['id'] for x in vulns): raise ConfigError('Invalid OSV records')
                findings.extend({'ecosystem':e,'name':n,'version':v,'id':x['id']} for x in vulns)
                checked+=1
        return {'status':'queried' if records else 'empty inventory','checked':checked,'total':len(records),'findings':findings}
    except (OSError,ValueError,KeyError,TypeError,AttributeError,ConfigError) as exc:
        return {'status':'unavailable or incomplete','checked':checked,'total':len(records),'findings':findings,'error':type(exc).__name__}


def _uv_version():
    exe=shutil.which('uv')
    if not exe: return None
    try:
        out=subprocess.run([exe,'--version'],capture_output=True,text=True,timeout=5,check=True).stdout
        parts=out.split()
        return parts[1] if len(parts)>=2 and parts[0]=='uv' and version_tuple(parts[1]) is not None else 'unrecognised'
    except (OSError,subprocess.SubprocessError): return 'unavailable'


def freshness(components, uv_version):
    """Query only public project-declared names; do not guess version ordering."""
    public={(r['ecosystem'],r['name']):r['version'] for r in components if r['scope'] in ('optional reviewed candidate','development direct')}
    rows=[]
    targets=[(e,n,v, 'https://pypi.org/pypi/'+quote(n,safe='')+'/json' if e=='PyPI' else 'https://registry.npmjs.org/'+quote(n,safe='')+'/latest') for (e,n),v in sorted(public.items())]
    targets += [('GitHub','uv',uv_version,'https://api.github.com/repos/astral-sh/uv/releases/latest'),('GitHub','Ollama managed pin',OLLAMA_VERSION,'https://api.github.com/repos/ollama/ollama/releases/latest'),('GitHub','Python standalone build pin',PYTHON_BUILD_RELEASE,'https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest')]
    for ecosystem,name,current,url in targets:
        row={'ecosystem':ecosystem,'name':name,'current':current}
        try:
            doc=_json(url)
            latest=doc['info']['version'] if ecosystem=='PyPI' else doc['version'] if ecosystem=='npm' else doc['tag_name'].removeprefix('v')
            if not isinstance(latest,str) or not latest: raise ConfigError('Invalid registry version')
            row.update(latest=latest,status='matches published latest' if current==latest else 'different; review compatibility and advisories' if current else 'not installed')
        except (OSError,ValueError,KeyError,TypeError,AttributeError,ConfigError) as exc:
            row.update(status='unavailable',error=type(exc).__name__)
        rows.append(row)
    return rows


def preflight(root, *, online=False, checkout=CHECKOUT):
    system=health(root); manifest=inventory(checkout); scanned=source_scan(checkout)
    installed=audit()['environment_packages']; uv_version=_uv_version()
    components=manifest['components']+[{'ecosystem':'PyPI',**r,'scope':'installed environment'} for r in installed]
    osv=advisory_scan(components) if online else {'status':'not queried','findings':[]}
    versions=freshness(components,uv_version) if online else []
    warnings=[]
    for row in installed:
        reviewed=OPTIONAL.get(_name(row['name']))
        if reviewed and row['version']!=reviewed:
            warnings.append(row['name']+' '+row['version']+' differs from reviewed candidate '+reviewed+'; check advisories and compatibility.')
    if uv_version and (version_tuple(uv_version) is None or version_tuple(uv_version)<version_tuple(UV_FLOOR)):
        warnings.append('Installed uv is below the reviewed floor or unrecognised. Direct Python launch remains available.')
    if manifest['npm_lock'].startswith(('missing','invalid')): warnings.append(manifest['npm_lock'])
    if system['security_runtime'].get('review_due'): warnings.append('Native policy review is older than 30 days; review new advisories and vendor patches.')
    if not system['security_runtime']['meets_reviewed_floors']: warnings.append('Native runtime requires remediation or documented vendor review; use runtime-setup for an approved isolated interpreter.')
    if not online: warnings.append('Live advisories and latest versions were not queried.')
    if online and osv['status']!='queried': warnings.append('Live advisory query is incomplete; do not interpret an empty finding list as clean.')
    if online and any(r['status']=='unavailable' for r in versions): warnings.append('Latest version checks are incomplete.')
    if scanned['findings']: warnings.append('Source heuristic findings require manual review.')
    # Keep advisory query success distinct from coverage of the declared graph.
    # The missing npm lock is not a failed OSV request, but does prevent a
    # complete dependency assessment. Do not label either case as clearance.
    coverage_reasons=[]
    if not online:
        coverage_reasons.append('Online advisory and registry checks were not requested.')
    else:
        if osv['status']!='queried' or osv.get('checked')!=osv.get('total'):
            coverage_reasons.append(f"OSV: {osv.get('checked',0)}/{osv.get('total',0)} package versions checked ({osv.get('error',osv['status'])}).")
        for row in versions:
            if row['status']=='unavailable':
                coverage_reasons.append(f"Version lookup unavailable: {row['name']} ({row.get('error','unknown error')}).")
    if not manifest['npm_lock'].startswith('present'):
        coverage_reasons.append('Frontend development dependency graph: '+manifest['npm_lock'])
    complete=online and not coverage_reasons
    ready=system['ready'] and system['security_runtime']['meets_reviewed_floors'] and all(c['passed'] for c in manifest['checks']) and not scanned['findings'] and not osv['findings'] and (not online or complete)
    return {'checked_at':datetime.now(timezone.utc).isoformat(),'ready':ready,'online_requested':online,'dependency_coverage_complete':complete,'coverage_reasons':coverage_reasons,'system':system,'manifests':manifest,'installed_distributions':installed,'uv':{'current':uv_version,'reviewed_minimum':UV_FLOOR},'source_heuristics':scanned,'advisories':osv,'freshness':versions,'warnings':warnings,'limitations':'Not a security certification. Native libraries, OS packages, browser, model runtimes, optional native drivers, package provenance and undisclosed vulnerabilities require separate assessment.'}
