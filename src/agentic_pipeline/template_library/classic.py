"""Native graph definitions for the established workflow catalogue."""
from ..contracts import Pipeline, ConfigError
from ..local_model import SCHEMA
from .roles import ROLES, agent_template, TEXT_SCHEMA
from .schemas import SEVERITY_SCHEMA, LATENCY_SCHEMA, TICKET_INPUT, MEETING_INPUT, TICKET_OUTPUT, MEETING_OUTPUT
TEMPLATE_NAMES=('clean','profile','classify','hash','convert','document-extraction','multi-agent-analysis','research-synthesis','record-enrichment','local-qa','generator-reviewer','data-quality-audit','event-severity-summary','latency-statistics','support-ticket-triage','meeting-action-items')
AI_TEMPLATES=set(TEMPLATE_NAMES)-{'clean','profile','classify','hash','convert','data-quality-audit','event-severity-summary','latency-statistics'}
def pipeline_template(kind,source,destination,model='tiny-classifier',*,query=None,source_options=None):
    def n(id,kind,deps=(),**cfg): return {'id':id,'kind':kind,'depends_on':list(deps),'config':cfg}
    nodes=[n('input','input',path=source,**(source_options or {}))]; last='input'
    if kind=='clean': nodes.extend([n('clean','normalise',(last,)),n('unique','deduplicate',('clean',))]); last='unique'
    elif kind=='profile': nodes.append(n('profile','profile',(last,))); last='profile'
    elif kind=='classify': nodes.extend([n('classify','agent',(last,),**agent_template('classification',model,SCHEMA)),n('validate','validate',('classify',),schema=SCHEMA)]); last='validate'
    elif kind=='hash': nodes.append(n('integrity','hash',(last,))); last='integrity'
    elif kind=='data-quality-audit':
        nodes.extend([n('raw-profile','profile',('input',)),n('raw-report','rename',('raw-profile',),mapping={'records':'raw_records','fields':'raw_fields'}),n('normalise','normalise',('input',)),n('unique','deduplicate',('normalise',)),n('clean-profile','profile',('unique',)),n('clean-report','rename',('clean-profile',),mapping={'records':'unique_records','fields':'unique_fields'}),n('audit','bundle',('raw-report','clean-report'),max_items=2)]); last='audit'
    elif kind=='event-severity-summary':
        nodes.extend([n('normalise','normalise',('input',)),n('check','validate',('normalise',),schema=SEVERITY_SCHEMA),n('severity','select',('check',),fields=['severity']),n('counts','group',('severity',),field='severity',max_items=100000),n('rank','sort',('counts',),field='count',descending=True)]); last='rank'
    elif kind=='latency-statistics':
        nodes.extend([n('check','validate',('input',),schema=LATENCY_SCHEMA),n('latency','select',('check',),fields=['latency_ms']),n('statistics','statistics',('latency',),field='latency_ms',max_items=100000)]); last='statistics'
    elif kind in ('support-ticket-triage','meeting-action-items'):
        if model=='tiny-classifier': raise ConfigError('This template needs an instruction-following model')
        ticket=kind=='support-ticket-triage'
        source_schema=TICKET_INPUT if ticket else MEETING_INPUT
        output_schema=TICKET_OUTPUT if ticket else MEETING_OUTPUT
        identifier='ticket_id' if ticket else 'meeting_id'
        cfg=agent_template('classification' if ticket else 'extraction',model,output_schema)
        cfg['objective']+=(' Copy ticket_id exactly. Classify access problems, billing, software bugs and feature requests; use other for known out-of-scope issues and unknown for ambiguous cases. Assess impact separately from urgency: individual, multiple users or service-wide only when stated; use unknown if scope is unclear. High urgency requires stated time-critical impact, not simply emphatic language. Summarise the problem without adding a diagnosis. Quote a contiguous exact excerpt supporting the classification, or empty if unavailable. This is review-only triage; do not send replies or change a ticket.' if ticket else ' Copy meeting_id exactly. Extract up to five explicitly agreed future actions, not suggestions, completed tasks or discussion topics. Prefer consequential commitments if more than five are present. Describe each task as an actionable verb phrase. Copy named owners and stated deadlines verbatim; use empty strings if absent. Include a contiguous exact excerpt for each commitment. Deduplicate repeated commitments and return an empty actions array when none are agreed.')
        nodes.extend([n('check-input','validate',('input',),schema=source_schema),n('model-input','select',('check-input',),fields=[identifier,'text']),n('extract','agent',('model-input',),**cfg),n('check-output','validate',('extract',),schema=output_schema)]); last='check-output'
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
            nodes.extend([n('retrieve','retrieve',('input',),query=query,limit=5),n('bundle','bundle',('retrieve',),max_items=5),a('answer','research',('bundle',),'Answer the following configured question. Cite source_record and exact excerpts from the retrieved record; do not invent character offsets when unavailable. Question: '+query)]); last='answer'
        elif kind=='record-enrichment':
            nodes.extend([a('enrich','enrichment',('input',),'Use only information already present in the record; no external lookup.')]); last='enrich'
        else:
            nodes.extend([a('generate','report',('input',)),n('review-input','bundle',('input','generate'),max_items=100),a('review','critic',('review-input',)),n('revision-input','bundle',('input','generate','review'),max_items=100),a('revise','report',('revision-input',),'Revise only material issues substantiated by the critique and original evidence. Preserve correct details, resolve contradictions where possible and state unresolved limitations. Return the revised report, not a discussion of the editing process.')]); last='revise'
        nodes.append(n('validate','validate',(last,),schema=TEXT_SCHEMA)); last='validate'
    elif kind!='convert': raise ConfigError('Unknown pipeline template')
    nodes.append(n('export','output',(last,),path=destination))
    return Pipeline.parse({'id':kind,'nodes':nodes})
