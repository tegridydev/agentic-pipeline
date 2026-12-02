"""Local dependency inventory and explicit opt-in OSV queries.

An empty project dependency list is not a security certification. Audit the actual
interpreter environment (including optional database drivers) when requested.
"""
from .validation_primitives import package_name
import importlib.metadata as metadata
import json,platform,urllib.request,urllib.error
from .providers import NoRedirect
from .contracts import parse_json,ConfigError

def audit(online=False):
    packages=sorted({(d.metadata.get('Name'),d.version) for d in metadata.distributions() if d.metadata.get('Name') and d.version})
    inventory=[{'name':n,'version':v} for n,v in packages]
    result={'declared_runtime_dependencies':[], 'environment_packages':inventory,'python':platform.python_version(),'interpreter_and_os':'not audited','live_vulnerability_database':'not queried','findings':[]}
    from .runtime_security import report
    result['native_runtime_policy']=report()
    if not online: return result
    if not inventory:
        result['live_vulnerability_database']='no installed distributions to query'; return result
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    try:
        for start in range(0,len(inventory),100):
            batch=inventory[start:start+100]
            body={'queries':[{'package':{'ecosystem':'PyPI','name':x['name']},'version':x['version']} for x in batch]}
            req=urllib.request.Request('https://api.osv.dev/v1/querybatch',data=json.dumps(body).encode(),headers={'Content-Type':'application/json'})
            with opener.open(req,timeout=10) as response:
                raw=response.read(4_000_001)
                if len(raw)>4_000_000: raise ValueError('Oversized OSV response')
                rows=parse_json(raw.decode())['results']
            if not isinstance(rows,list) or len(rows)!=len(batch): raise ValueError('Incomplete OSV response')
            for item,row in zip(batch,rows):
                if not isinstance(row,dict) or set(row)-{'vulns','next_page_token'} or row.get('next_page_token'): raise ValueError('Malformed or paginated OSV result; audit incomplete')
                vulnerabilities=row.get('vulns',[])
                if not isinstance(vulnerabilities,list) or any(not isinstance(v,dict) or not isinstance(v.get('id'),str) or not v['id'] for v in vulnerabilities): raise ValueError('Invalid vulnerability response')
                for vulnerability in vulnerabilities: result['findings'].append({**item,'id':vulnerability['id']})
        result['live_vulnerability_database']='queried'
    except (OSError,ValueError,KeyError,TypeError,ConfigError,AttributeError) as exc:
        result['live_vulnerability_database']='unavailable or incomplete'; result['error']=type(exc).__name__
    return result


def sbom():
    """CycloneDX inventory of the actual Python environment, not OS components."""
    from urllib.parse import quote
    from . import __version__
    components=[{'type':'library','name':p['name'],'version':p['version'],'purl':'pkg:pypi/'+quote(p['name'].lower().replace('_','-'),safe='')+'@'+quote(p['version'],safe='')} for p in audit()['environment_packages']]
    from .runtime_security import report
    native=report()
    # These are observed host components, not binaries distributed by Pipeline.
    properties=[{'name':'pipeline:inventory:scope','value':'Observed Python environment; not a complete OS inventory'}]
    properties.extend({'name':'pipeline:observed-runtime:'+c['name'],'value':c['current']} for c in native['checks'])
    return {'bomFormat':'CycloneDX','specVersion':'1.5','version':1,'metadata':{'component':{'type':'application','name':'agentic-pipeline','version':__version__},'properties':properties},'components':components}


def offline_audit(snapshot):
    """Match explicit affected PyPI versions in an imported OSV JSON list.

    Ranges are deliberately unresolved, never silently interpreted as clean.
    """
    import re
    norm=package_name
    if not isinstance(snapshot,list): raise ConfigError('Expected list of OSV records')
    result=audit(); result['offline_snapshot']='user-supplied; freshness and authenticity unverified'; unresolved=[]
    by_name={}
    for installed in result['environment_packages']:
        by_name.setdefault(norm(installed['name']),[]).append(installed)
    for advisory in snapshot:
        if not isinstance(advisory,dict) or not isinstance(advisory.get('id'),str) or not isinstance(advisory.get('affected'),list): raise ConfigError('Invalid OSV record')
        if advisory.get('withdrawn'): continue
        for affected in advisory['affected']:
            if not isinstance(affected,dict): raise ConfigError('Invalid OSV affected entry')
            pkg=affected.get('package',{}); versions=affected.get('versions',[])
            if not isinstance(pkg,dict): raise ConfigError('Invalid OSV package')
            if not isinstance(versions,list) or any(not isinstance(v,str) for v in versions): raise ConfigError('Invalid OSV versions')
            if pkg.get('ecosystem')!='PyPI': continue
            if not isinstance(pkg.get('name'),str): raise ConfigError('Invalid OSV package name')
            for installed in by_name.get(norm(pkg['name']),()):
                if installed['version'] in versions: result['findings'].append({**installed,'id':advisory['id']})
                elif affected.get('ranges'): unresolved.append({**installed,'id':advisory['id'],'reason':'range evaluation not implemented'})
    result['unresolved']=unresolved; result['complete']=False
    return result
