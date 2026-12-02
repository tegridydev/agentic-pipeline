"""Objective-first planning and editable graph operations. No model-generated code."""
from .durability import publish_new
from copy import deepcopy
from graphlib import TopologicalSorter, CycleError
from pathlib import Path
from .contracts import Pipeline, ConfigError, ident
from .templates import pipeline_template, TEXT_SCHEMA, TEMPLATE_NAMES
from .processors import OUTPUTS
from .intelligence.catalog import SPECS

OBJECTIVES = {'Clean and deduplicate':'clean','Profile data':'profile','Convert format':'convert','Fingerprint records':'hash','Classify records':'classify','Extract information':'document-extraction','Analyse with agents':'multi-agent-analysis','Research synthesis':'research-synthesis','Enrich records':'record-enrichment','Ask a question':'local-qa','Generate and review':'generator-reviewer','Audit dataset quality':'data-quality-audit','Summarise event severity':'event-severity-summary','Calculate latency statistics':'latency-statistics','Triage support tickets':'support-ticket-triage','Extract meeting actions':'meeting-action-items','Custom objective':'custom'}

OBJECTIVES.update({spec.title:spec.name for spec in SPECS.values()})

def plan(source: dict, objective: str, destination: str, *, model='tiny-classifier', instruction='', scope='Each record', name='workflow') -> Pipeline:
    """Create a deterministic, inspectable plan; custom goals are model instructions only."""
    ident(name)
    if objective not in OBJECTIVES: raise ConfigError('Unknown objective')
    if Path(destination).suffix[1:].lower() not in OUTPUTS: raise ConfigError('Choose a supported output extension')
    if scope not in ('Each record','Whole collection'): raise ConfigError('Unknown processing scope')
    kind=OBJECTIVES[objective]
    if kind=='custom':
        if not isinstance(instruction,str) or not instruction.strip() or len(instruction)>8000: raise ConfigError('Describe an objective (1–8000 characters)')
        if model=='tiny-classifier': raise ConfigError('Choose a configured instruction-following model, not the tiny classifier')
        nodes=[{'id':'input','kind':'input','config':source}]; last='input'
        if scope=='Whole collection':
            nodes.append({'id':'collect','kind':'bundle','depends_on':[last],'config':{'max_items':100}}); last='collect'
        nodes.extend([{'id':'agent','kind':'agent','depends_on':[last],'config':{'model':model,'objective':instruction,'schema':TEXT_SCHEMA,'iterations':4,'repairs':1,'tools':[]}}, {'id':'export','kind':'output','depends_on':['agent'],'config':{'path':destination}}])
        return Pipeline.parse({'id':name,'nodes':nodes})
    if kind in SPECS:
        if (not isinstance(source,dict) or set(source)-{'path','format','encoding'} or
                not isinstance(source.get('path'),str) or Path(source['path']).suffix.lower()!='.jsonl' or
                source.get('format','jsonl')!='jsonl' or source.get('encoding','utf-8') not in ('utf-8','utf-8-sig') or
                Path(destination).suffix.lower()!='.jsonl' or scope!='Each record'):
            raise ConfigError('Intelligence templates require prepared UTF-8 JSONL input/output and each-record scope')
        p=pipeline_template(kind,source['path'],destination,model)
    else:
        p=pipeline_template(kind,source.get('path','unused'),destination,model,query=instruction)
    raw=p.snapshot(); raw['id']=name; raw['nodes'][0]['config']=source
    return Pipeline.parse(raw)

class GraphDraft:
    def __init__(self,pipeline):
        self.raw=deepcopy(pipeline.snapshot()); self.raw['nodes']=list(self.raw['nodes'])
    @property
    def nodes(self): return self.raw['nodes']
    def get(self,nid):
        for n in self.nodes:
            if n['id']==nid: return n
        raise ConfigError('Unknown node')
    def add(self,kind,config):
        from .engine import BUILTINS
        if kind not in BUILTINS: raise ConfigError('Unknown node kind')
        if len(self.nodes)>=256: raise ConfigError('Node limit reached')
        used={n['id'] for n in self.nodes}; i=1
        while f'{kind}-{i}' in used: i+=1
        nid=f'{kind}-{i}'; self.nodes.append({'id':nid,'kind':kind,'config':deepcopy(config),'depends_on':[]}); return nid
    def connect(self,src,dst):
        a,b=self.get(src),self.get(dst)
        if src==dst or a['kind']=='output' or b['kind']=='input': raise ConfigError('Invalid connection direction')
        old=list(b.get('depends_on',[]))
        b['depends_on']=list(dict.fromkeys([*old,src]))
        try: list(TopologicalSorter({n['id']:n.get('depends_on',[]) for n in self.nodes}).static_order())
        except CycleError:
            b['depends_on']=old; raise ConfigError('Connection would create a cycle') from None
    def disconnect(self,src,dst):
        n=self.get(dst); n['depends_on']=[x for x in n.get('depends_on',[]) if x!=src]
        if (n.get('when') or {}).get('node')==src: n['when']=None
    def remove(self,nid):
        self.get(nid)
        for n in self.nodes: self.disconnect(nid,n['id'])
        self.nodes[:]=[n for n in self.nodes if n['id']!=nid]
    def pipeline(self): return Pipeline.parse(self.raw)
    def layout(self):
        graph={n['id']:n.get('depends_on',[]) for n in self.nodes}; depth={}; counts={}; result={}
        for nid in TopologicalSorter(graph).static_order():
            d=max((depth[x]+1 for x in graph[nid]),default=0); depth[nid]=d; row=counts.get(d,0); counts[d]=row+1; result[nid]=(35+d*230,40+row*135)
        return result

def import_file(root,source,*,max_bytes=128*1024**2):
    """Explicit local import into the workspace, never follow links or overwrite files."""
    import os, tempfile, uuid
    from .security import safe_path,open_input
    from .processors import FORMATS
    root=Path(root).resolve(); source=Path(source).absolute()
    if source.suffix[1:].lower() not in FORMATS-{'directory','artifact','inline'}: raise ConfigError('Unsupported file format')
    safe_path(source.parent,source.name)
    directory=safe_path(root,'input/imported'); directory.mkdir(parents=True,exist_ok=True)
    relative=f'input/imported/{uuid.uuid4().hex}{source.suffix.lower()}'
    dest=safe_path(root,relative); fd,tmp=tempfile.mkstemp(dir=directory,prefix='.import-')
    try:
        with os.fdopen(fd,'wb') as out,open_input(source.parent,source) as inp:
            total=0
            while chunk:=inp.read(262144):
                total+=len(chunk)
                if total>max_bytes: raise ConfigError('Input exceeds import size limit')
                out.write(chunk)
            out.flush(); os.fsync(out.fileno())
        publish_new(tmp,dest)
    finally: Path(tmp).unlink(missing_ok=True)
    return relative
