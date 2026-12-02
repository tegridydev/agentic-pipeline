"""Editable templates. Model-specific correctness remains the caller's responsibility."""
from .contracts import Pipeline,ConfigError
from .local_model import SCHEMA
ROLES={
 'extraction':'Extract explicit facts from the input. Do not invent missing data.',
 'classification':'Classify the input using only the allowed categories.',
 'summarisation':'Summarise the input accurately, preserving important source details.',
 'analysis':'Identify patterns and observations supported by the provided input.',
 'enrichment':'Enrich records only using the supplied evidence.',
 'research':'Synthesize the provided sources; distinguish evidence and uncertainty.',
 'validation':'Evaluate the input against the stated requirements.',
 'critic':'Identify unsupported claims and inconsistencies.',
 'reconciliation':'Compare provided results, preserving disagreements.',
 'report':'Produce a report from the provided evidence.',
 'routing':'Select only an allowed route from the schema.'}

def agent_template(role,model,schema):
    if role not in ROLES: raise ConfigError('Unknown agent role')
    return {'model':model,'objective':ROLES[role],'schema':schema,'iterations':4,'repairs':1,'tools':[]}

TEMPLATE_NAMES=('clean','profile','classify','hash','convert','document-extraction','multi-agent-analysis','research-synthesis','record-enrichment','local-qa','generator-reviewer')
AI_TEMPLATES=set(TEMPLATE_NAMES)-{'clean','profile','classify','hash','convert'}
TEXT_SCHEMA={'type':'object','properties':{'text':{'type':'string','minLength':1,'maxLength':12000}},'required':['text'],'additionalProperties':False}

def pipeline_template(kind,source,destination,model='tiny-classifier',*,query=None,source_options=None):
    def n(id,kind,deps=(),**cfg): return {'id':id,'kind':kind,'depends_on':list(deps),'config':cfg}
    nodes=[n('input','input',path=source,**(source_options or {}))]; last='input'
    if kind=='clean': nodes.extend([n('clean','normalise',(last,)),n('unique','deduplicate',('clean',))]); last='unique'
    elif kind=='profile': nodes.append(n('profile','profile',(last,))); last='profile'
    elif kind=='classify': nodes.extend([n('classify','agent',(last,),**agent_template('classification',model,SCHEMA)),n('validate','validate',('classify',),schema=SCHEMA)]); last='validate'
    elif kind=='hash': nodes.append(n('integrity','hash',(last,))); last='integrity'
    elif kind in AI_TEMPLATES:
        if model=='tiny-classifier': raise ConfigError('This template needs an instruction-following model')
        def a(id,role,deps,objective=None):
            cfg=agent_template(role,model,TEXT_SCHEMA)
            if objective: cfg['objective']+=' '+objective
            return n(id,'agent',deps,**cfg)
        if kind=='document-extraction':
            nodes.extend([n('chunks','chunk',('input',),size=2000,overlap=100),a('extract','extraction',('chunks',))]); last='extract'
        elif kind=='multi-agent-analysis':
            nodes.extend([a('analyse','analysis',('input',)),a('critique','critic',('input',)),n('bundle','bundle',('input','analyse','critique'),max_items=100),a('report','reconciliation',('bundle',))]); last='report'
        elif kind in ('research-synthesis','local-qa'):
            if not isinstance(query,str) or not query.strip(): raise ConfigError('A retrieval query is required')
            nodes.extend([n('retrieve','retrieve',('input',),query=query,limit=5),n('bundle','bundle',('retrieve',),max_items=5),a('answer','research',('bundle',),'Answer this question using supplied evidence only and identify evidence offsets: '+query)]); last='answer'
        elif kind=='record-enrichment':
            nodes.extend([a('enrich','enrichment',('input',),'Use only information already present in the record; no external lookup.')]); last='enrich'
        else:
            nodes.extend([a('generate','report',('input',)),n('review-input','bundle',('input','generate'),max_items=100),a('review','critic',('review-input',)),n('revision-input','bundle',('input','generate','review'),max_items=100),a('revise','report',('revision-input',),'Revise the draft in light of the critique and source evidence.')]); last='revise'
        nodes.append(n('validate','validate',(last,),schema=TEXT_SCHEMA)); last='validate'
    elif kind!='convert': raise ConfigError('Unknown pipeline template')
    nodes.append(n('export','output',(last,),path=destination))
    return Pipeline.parse({'id':kind,'nodes':nodes})
