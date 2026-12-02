"""Workflow editing and model configuration operations."""
from .durability import publish_new, sync_directory
from pathlib import Path
import json,os,tempfile
from .contracts import Pipeline,PipelineError,parse_json
from .security import safe_path

def save_definition(root,relative,raw,engine):
    p=Pipeline.parse(parse_json(raw)); order=engine.validate(p)
    if not relative.startswith('pipelines/') or not relative.endswith('.json'): raise PipelineError('Save under pipelines/ as JSON')
    path=safe_path(root,relative); path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(dir=path.parent,prefix='.draft-')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(p.snapshot(),f,indent=2); f.flush(); os.fsync(f.fileno())
        publish_new(name,path) # refuse overwrite
    finally: Path(name).unlink(missing_ok=True)
    return order

def edit_pipeline(root,engine):
    from .engine import BUILTINS
    from .templates import pipeline_template,TEMPLATE_NAMES,AI_TEMPLATES
    from .contracts import load_definition
    kind=input('Template ('+'/'.join(TEMPLATE_NAMES)+'/custom/edit): ').strip()
    if kind=='edit': raw=load_definition(safe_path(root,input('Existing JSON/TOML path: ').strip())).snapshot(); raw['nodes']=list(raw['nodes'])
    elif kind=='custom': raw={'id':input('Pipeline ID: ').strip(),'nodes':[]}
    else:
        source=input('Input path: ').strip(); output=input('Output path: ').strip()
        model=input('Configured model: ').strip() if kind in AI_TEMPLATES else 'tiny-classifier'
        query=input('Retrieval question: ').strip() if kind in ('local-qa','research-synthesis') else None
        raw=pipeline_template(kind,source,output,model,query=query).snapshot(); raw['nodes']=list(raw['nodes'])
    while True:
        print('Nodes: '+', '.join(n['id']+' ← '+','.join(n.get('depends_on',[])) for n in raw['nodes']))
        action=input('add / edit / remove / limits / preview / save / exit: ').strip().lower()
        if action=='exit': return
        if action in ('add','edit'):
            nid=input('Node ID: ').strip(); print('Kinds: '+', '.join(sorted(BUILTINS)))
            existing=next((i for i,n in enumerate(raw['nodes']) if n['id']==nid),None)
            if (action=='add' and existing is not None) or (action=='edit' and existing is None): print('Node ID conflict or missing'); continue
            node=parse_json(input('Complete node JSON (kind, depends_on, config, optional contracts/batch settings): ')); node['id']=nid
            from .contracts import Node
            Node.parse(node)
            if existing is None: raw['nodes'].append(node)
            else: raw['nodes'][existing]=node
        elif action=='remove':
            nid=input('Remove node ID: ').strip(); raw['nodes']=[n for n in raw['nodes'] if n['id']!=nid]
        elif action=='limits': raw['limits']=parse_json(input('Limits JSON: '))
        elif action in ('preview','save'):
            try:
                p=Pipeline.parse(raw); print(json.dumps(p.snapshot(),indent=2)); print('Execution order:',' -> '.join(engine.validate(p)))
                if action=='save': print(save_definition(root,input('New path (pipelines/name.json): ').strip(),json.dumps(p.snapshot()),engine)); return
            except (PipelineError,ValueError,TypeError) as exc: print('Invalid draft:',type(exc).__name__)

def save_model(root,name,raw,*,replace=False):
    from .contracts import ident,load_json
    from .providers import Model
    from dataclasses import asdict
    ident(name)
    if name=='tiny-classifier': raise PipelineError('Reserved model name')
    model=Model.parse(raw); path=safe_path(root,'models.json')
    models=load_json(path) if path.exists() else {}
    if not isinstance(models,dict): raise PipelineError('Invalid model configuration')
    if name in models and not replace: raise PipelineError('Model already exists; use explicit replace')
    models[name]=asdict(model)
    # Trusted local user operation. Concurrent config editors must be coordinated.
    fd,temp=tempfile.mkstemp(dir=root,prefix='.model-config-')
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(models,f,indent=2); f.flush(); os.fsync(f.fileno())
        if path.exists():
            os.replace(temp,path)
            sync_directory(path.parent)
        else: publish_new(temp,path)
    finally: Path(temp).unlink(missing_ok=True)
