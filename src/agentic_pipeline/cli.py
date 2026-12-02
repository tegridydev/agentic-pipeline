"""Scriptable commands and a no-dependency interactive terminal launcher."""
from __future__ import annotations
import argparse,asyncio,json,sqlite3,sys
from pathlib import Path
from .contracts import PipelineError,load_json,load_definition
from .security import safe_path

def dump(x): print(json.dumps(x,indent=2,ensure_ascii=True))
def models(root):
    p=safe_path(root,'models.json'); return load_json(p) if p.exists() else {}
def definition(root,path): return load_definition(safe_path(root,path))
def doctor(root):
    from .setup import health
    return health(root)
def main(argv=None):
    parser=argparse.ArgumentParser(prog='agentic.py', description='Agentic Pipeline | interactive launcher or scriptable commands'); parser.add_argument('--root',type=Path,default=Path.cwd()); parser.add_argument('--allow-outdated-runtime',action='store_true',help='Development only: explicitly accept an outdated or unverified native runtime'); sub=parser.add_subparsers(dest='cmd')
    from . import __version__
    parser.add_argument('--version',action='version',version='Agentic Pipeline '+__version__)
    parser.add_argument('--quiet',action='store_true',help='Suppress progress events, retain JSON results'); gui=sub.add_parser('gui',help='Launch local TypeScript Studio'); gui.add_argument('--port',type=int,default=0); gui.add_argument('--no-browser',action='store_true'); sub.add_parser('init'); setup=sub.add_parser('setup',help='Check and initialise local workspace'); setup.add_argument('--discover',action='store_true',help='Probe fixed loopback model endpoints'); setup.add_argument('--connect',nargs=2,metavar=('SERVICE','MODEL'),help='Configure a discovered local model explicitly'); setup.add_argument('--connection-name',default='local-primary'); sub.add_parser('doctor'); sub.add_parser('security-check',help='Check dated upstream security floors'); au=sub.add_parser('audit'); au.add_argument('--online',action='store_true',help='Send installed package names and versions to OSV'); au.add_argument('--snapshot',help='Workspace-relative OSV JSON list'); sub.add_parser('sbom'); sub.add_parser('local-test'); sub.add_parser('builder'); sub.add_parser('agents')
    pre=sub.add_parser('preflight',help='System, source and dependency checks'); pre.add_argument('--online',action='store_true',help='Query public registries and send installed package names and versions to OSV')
    rt=sub.add_parser('runtime-setup',help='Prepare or install a verified isolated Python runtime'); rt.add_argument('--plan',action='store_true',help='Show the approved download without installing'); rt.add_argument('--approve-download',action='store_true',help='Explicitly approve the pinned runtime download')
    ai=sub.add_parser('local-ai',help='Hardware, local runtime presets and model setup'); ai.add_argument('action',choices=['catalogue','discover','probe','pull','lm-inventory','lm-load','lm-unload','benchmark']); ai.add_argument('name',nargs='?'); ai.add_argument('--runtime',default='ollama'); ai.add_argument('--url'); ai.add_argument('--key-env',default=''); ai.add_argument('--mode',choices=['json','tool','embedding'],default='json'); ai.add_argument('--digest'); ai.add_argument('--approve-download',action='store_true'); ai.add_argument('--context',type=int,default=8192); ai.add_argument('--limit',type=int,default=320)
    managed=sub.add_parser('managed-ai',help='Install and serve a workspace-owned local AI runtime'); managed.add_argument('action',choices=['install','serve']); managed.add_argument('model',nargs='?',default='granite4.2:3b')
    auto=sub.add_parser('automations'); auto.add_argument('action',choices=['list','attempts','add','enable','disable','delete','tick','worker']); auto.add_argument('name',nargs='?'); auto.add_argument('--pipeline'); auto.add_argument('--mode',choices=['interval','folder','modified','daily','weekly'],default='interval'); auto.add_argument('--minutes',type=int,default=15); auto.add_argument('--folder',default='input'); auto.add_argument('--pattern',default='*'); auto.add_argument('--input',default='input'); auto.add_argument('--at',default='09:00'); auto.add_argument('--days',type=int,nargs='+',default=[0])
    mem=sub.add_parser('memory'); mem.add_argument('action',choices=['list','set','delete','search','prune']); mem.add_argument('scope'); mem.add_argument('key',nargs='?'); mem.add_argument('value',nargs='?'); mem.add_argument('--query',default=''); mem.add_argument('--age',type=int)
    cache=sub.add_parser('cache'); cache.add_argument('action',choices=['list','clear','prune']); cache.add_argument('--age',type=int); cache.add_argument('--bytes',type=int)
    v=sub.add_parser('validate'); v.add_argument('path')
    r=sub.add_parser('run'); r.add_argument('path'); r.add_argument('--dry-run',action='store_true'); r.add_argument('--approve',action='store_true')
    m=sub.add_parser('models'); m.add_argument('action',choices=['list','test','set']); m.add_argument('name',nargs='?'); m.add_argument('--config'); m.add_argument('--replace',action='store_true'); m.add_argument('--infer',action='store_true',help='Run a synthetic inference probe, not just discovery')
    h=sub.add_parser('runs'); h.add_argument('action',choices=['list','inspect','resume','pause','cancel','manifest','dead-letters','export-dead-letters','interrupted','events']); h.add_argument('id',nargs='?'); h.add_argument('--approve',action='store_true'); h.add_argument('--status'); h.add_argument('--pipeline'); h.add_argument('--destination'); h.add_argument('--node'); h.add_argument('--limit',type=int); h.add_argument('--offset',type=int,default=0); h.add_argument('--after',type=int,default=0)
    a=sub.add_parser('artifacts'); a.add_argument('action',choices=['list','lineage','preview','orphans']); a.add_argument('digest',nargs='?'); a.add_argument('--limit',type=int,default=20)
    backup=sub.add_parser('workspace',help='Offline workspace backup and restore'); backup.add_argument('action',choices=['backup','restore']); backup.add_argument('destination',type=Path); backup.add_argument('--offline-confirm',action='store_true',help='Confirm all other writers are stopped and source is trusted')
    args=parser.parse_args(argv); root=args.root.resolve(); cmd=args.cmd
    try:
        if cmd is None and not sys.stdin.isatty():
            print('Interactive terminal required. Use agentic.py --help or specify a command.', file=sys.stderr); return 2
        from .runtime_security import report as runtime_report
        if cmd=='runtime-setup':
            from .bootstrap import plan, install
            info=plan(); dump(info)
            if args.plan: return 0
            approved=args.approve_download or (sys.stdin.isatty() and input('Download and verify this isolated Python runtime? [y/N] ').strip().lower()=='y')
            if not approved:
                print('No download approved. Use --approve-download for noninteractive setup.',file=sys.stderr); return 3
            executable=install(approved=True)
            print('Verified interpreter ready: '+str(executable),file=sys.stderr)
            return 0
        # Only the source launcher may switch interpreters. SDK and test calls
        # with an explicit argv retain their original runtime and policy.
        if argv is None and not args.allow_outdated_runtime and not runtime_report()['meets_reviewed_floors']:
            from .bootstrap import installed, plan, install, relaunch
            candidate=installed()
            if candidate is None and cmd in (None,'gui','setup','init') and sys.stdin.isatty():
                from .terminal import Console, runtime_offer
                if runtime_offer(Console(), runtime_report(), plan()): candidate=install(approved=True)
                else: return 3
            if candidate is not None:
                return relaunch(candidate,sys.argv[1:])
        if cmd=='preflight':
            from .preflight import preflight
            result=preflight(root,online=args.online); dump(result); return 0 if result['ready'] else 3
        if cmd=='security-check':
            result=runtime_report(); dump(result); return 0 if result['meets_reviewed_floors'] else 3
        if cmd not in ('doctor','audit','sbom'):
            result=runtime_report()
            if not result['meets_reviewed_floors']:
                if not args.allow_outdated_runtime:
                    print('Security preflight blocked execution: run python agentic.py runtime-setup --plan, then runtime-setup to approve installation, or use a reviewed vendor runtime.',file=sys.stderr); return 3
                print('WARNING: outdated or unverified runtime; use trusted test data only.',file=sys.stderr)
        if argv is None and cmd in ('gui','init','setup'):
            from .preflight import inventory, source_scan
            manifests=inventory()
            failed=[c['name'] for c in manifests['checks'] if not c['passed']]
            if failed: raise PipelineError('Project manifest checks failed: '+', '.join(failed))
            if source_scan()['findings']:
                raise PipelineError('Source security heuristic flagged a pattern; run preflight and review the code')
            print('Local manifest and source checks passed. Live advisory checks are opt-in: preflight --online.',file=sys.stderr)
        if cmd=='gui':
            from .web_api import launch
            return launch(root,getattr(args,'port',0),not getattr(args,'no_browser',False))
        if not cmd:
            from .terminal import start
            return start(root, development=args.allow_outdated_runtime)
        if cmd=='automations':
            from .automation import Automations,worker
            if args.action=='worker': worker(root); return 0
            a=Automations(root)
            try:
                if args.action=='list': dump(a.list())
                elif args.action=='attempts': dump(a.attempts())
                elif args.action=='add': a.add(args.name,definition(root,args.pipeline),mode=args.mode,minutes=args.minutes,folder=args.folder,pattern=args.pattern,input_id=args.input,at=args.at,days=args.days)
                elif args.action in ('enable','disable'): a.enable(args.name,args.action=='enable')
                elif args.action=='delete': a.delete(args.name)
                else: a.tick()
            finally: a.close()
            return 0
        if cmd=='local-test':
            from .local_model import evaluate
            dump(evaluate()); return 0
        if cmd=='agents':
            from .templates import ROLES
            dump(ROLES); return 0
        if cmd=='doctor':
            report=doctor(root); dump(report); return 2 if not report['ready'] else 0 if report['security_runtime']['meets_reviewed_floors'] else 3
        if cmd=='sbom':
            from .audit import sbom
            dump(sbom()); return 0
        if cmd=='audit':
            from .audit import audit,offline_audit
            if args.snapshot and args.online: raise PipelineError('Choose one audit source')
            result=offline_audit(load_json(safe_path(root,args.snapshot),limit=16*1024**2)) if args.snapshot else audit(args.online); dump(result)
            return 3 if not result['native_runtime_policy']['meets_reviewed_floors'] or result['findings'] or result.get('unresolved') or (args.snapshot and not result.get('complete')) or (args.online and result['live_vulnerability_database']=='unavailable or incomplete') else 0
        if cmd=='workspace':
            from .workspace_backup import backup,restore
            if not args.offline_confirm: raise PipelineError('Stop all other workspace writers, trust the snapshot source and use --offline-confirm')
            dump(backup(root,args.destination) if args.action=='backup' else restore(root,args.destination)); return 0
        if cmd=='managed-ai':
            from .managed_ai import Manager
            from .setup import initialise
            import time
            initialise(root)
            manager=Manager(root)
            try:
                if args.action=='install':
                    if not sys.stdin.isatty(): raise PipelineError('Interactive approval required; use Studio or a terminal')
                    plan=manager.plan(args.model); dump(plan)
                    if input('Review source, licence and digests. Download and run this local AI? [y/N] ').strip().lower()!='y': return 0
                    manager.start(plan_id=plan['id'],approved=True)
                else: manager.start(restart=True)
                previous=None
                while True:
                    state=manager.status()
                    phase=state['phase']
                    if phase!=previous: dump(state); previous=phase
                    if not state['busy'] and not state['running']: return 0 if phase in ('Stopped','Cancelled') else 3
                    time.sleep(.5)
            finally: manager.close()
        if cmd=='local-ai':
            from .local_ai import model_catalogue,probe_runtime,pull_ollama,capability_probe,LMStudioManagement
            from .providers import Model
            if args.action=='catalogue': dump(model_catalogue(root))
            elif args.action=='discover': dump(asyncio.run(probe_runtime(args.runtime,args.url,args.key_env)))
            elif args.action=='pull': dump(asyncio.run(pull_ollama(args.name,expected_digest=args.digest,approved=args.approve_download)))
            elif args.action in ('lm-inventory','lm-load','lm-unload'):
                service=LMStudioManagement(args.url or 'http://127.0.0.1:1234/v1',args.key_env)
                dump(asyncio.run(service.inventory() if args.action=='lm-inventory' else service.load(args.name,args.context) if args.action=='lm-load' else service.unload(args.name)))
            else:
                raw=models(root).get(args.name)
                if raw is None: raise PipelineError('Unknown configured model')
                model=Model.parse(raw)
                if args.action=='benchmark':
                    from .pipelinebench import benchmark
                    result=asyncio.run(benchmark(model,args.limit)); dump(result); return 0 if result['passed']==result['executed'] else 3
                result=asyncio.run(capability_probe(model,args.mode)); dump(result); return 0 if result['passed'] else 3
            return 0
        if cmd in ('init','setup'):
            from .setup import initialise,discover_local,configure_local
            result=initialise(root)
            if getattr(args,'connect',None): result['connection']=configure_local(root,*args.connect,args.connection_name)
            if getattr(args,'discover',False): result['local_models']=asyncio.run(discover_local())
            dump(result); return 0
        from .engine import Engine
        from .providers import make_provider
        from .local_model import evaluate
        from .editing import edit_pipeline,save_model
        e=Engine(root,models(root))
        try:
            if cmd=='builder': edit_pipeline(root,e); return 0
            if cmd=='memory':
                from .contracts import ident,parse_json
                scope=ident(args.scope)
                if args.action=='list': dump(e.store.memory_list(scope,args.query))
                elif args.action=='search': dump(e.store.memory_search(scope,args.query))
                elif args.action=='prune': dump({'deleted':e.store.memory_prune(scope,args.age)})
                elif args.action=='set': e.store.memory_set(scope,ident(args.key),parse_json(args.value)); dump({'saved':True})
                else: dump({'deleted':e.store.memory_delete(scope,ident(args.key))})
                return 0
            if cmd=='cache':
                if args.action=='list': dump(e.store.cache_rows())
                elif args.action=='prune':
                    if args.age is None and args.bytes is None: raise PipelineError('Specify an age or byte quota')
                    dump(e.store.cache_prune(max_age_seconds=args.age,max_bytes=args.bytes))
                else: dump({'removed_entries':e.store.cache_clear()})
                return 0
            if cmd in ('validate','run'):
                p=definition(root,args.path)
                if cmd=='validate' or args.dry_run:
                    order=e.validate(p)
                    from .processors import input_files
                    dump({'valid':True,'order':order,'local_only':p.local_only,'nodes':p.snapshot()['nodes'],'input_files':{n.id:[str(f.relative_to(root)) for f in input_files(root,n.config,p.limits)] for n in p.nodes if n.kind=='input'}}); return 0
                e.on_event=None if args.quiet else lambda r,n,s: print(f'{n}: {s}',file=sys.stderr)
                result=asyncio.run(e.run(p,approved=args.approve)); dump(result); return 0 if result['status']=='completed' else 3
            if cmd=='models':
                if args.action=='list': dump(sorted(set(e.models)|set(e.providers)))
                elif args.action=='set':
                    from .contracts import parse_json
                    if args.name=='tiny-classifier': raise PipelineError('Reserved model name')
                    save_model(root,args.name,parse_json(args.config),replace=args.replace); dump({'saved':True})
                else:
                    if args.name not in e.models and args.name not in e.providers: raise PipelineError('Unknown model')
                    provider=e.providers[args.name] if args.name in e.providers else make_provider(e.models[args.name])
                    async def probe():
                        found=await provider.discover()
                        if not args.infer: return found
                        if args.name=='tiny-classifier': return evaluate()
                        from .schemas import validate
                        from .contracts import parse_json
                        schema={'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False}
                        result=await provider.chat([{'role':'user','content':'Return exactly one JSON object: {"ok": true}.'}],tools=[],schema=schema,max_tokens=64)
                        value=parse_json(result['message']['content']); validate(value,schema)
                        if value!={'ok':True}: raise PipelineError('Inference probe returned incorrect value')
                        return {'discovered':found,'inference':'passed','result':value}
                    dump(asyncio.run(probe()))
            elif cmd=='runs':
                if args.action=='list': dump(e.store.run_rows(args.limit,offset=args.offset,status=args.status or None,pipeline=args.pipeline or None))
                elif args.action=='events':
                    e.store.run(args.id); dump(list(e.store.iter_events(args.id,after=args.after,limit=args.limit if args.limit is not None else 200)))
                elif args.action=='interrupted':
                    interrupted=[]
                    for r in e.runs():
                        if r['status']!='running': continue
                        try:
                            with e.store.ownership(r['id']): interrupted.append(r)
                        except PipelineError: pass
                    dump(interrupted)
                elif args.action=='inspect': dump(e.inspect(args.id))
                elif args.action in ('pause','cancel'): dump({'requested':e.store.control(args.id,args.action)})
                elif args.action=='manifest':
                    from .management import manifest
                    dump(manifest(e.store,args.id))
                elif args.action=='dead-letters': dump(e.store.dead_letters(args.id,args.node))
                elif args.action=='export-dead-letters':
                    from .management import export_dead_letters
                    dump(export_dead_letters(e.store,args.id,args.destination,args.node))
                else:
                    result=asyncio.run(e.resume(args.id,approved=args.approve)); dump(result); return 0 if result['status']=='completed' else 3
            elif cmd=='artifacts':
                from .management import lineage,preview,orphan_candidates
                if args.action=='list': dump(e.artifacts())
                elif args.action=='lineage': dump(lineage(e.store,args.digest))
                elif args.action=='preview': dump(preview(e.store,args.digest,args.limit))
                else: dump(orphan_candidates(e.store))
        finally: e.close()
        return 0
    except (KeyboardInterrupt, EOFError): return 130
    except (PipelineError,OSError,ValueError,TypeError,KeyError,sqlite3.Error) as exc:
        from .terminal import display
        print('Error: '+display(str(exc) if isinstance(exc,PipelineError) else type(exc).__name__),file=sys.stderr); return 2
