"""Bounded advanced workflows using only existing version-2 node contracts."""
from __future__ import annotations
import json
from pathlib import Path

KINDS = ('evidence-contradiction-atlas', 'requirements-gap-analysis', 'grounded-qa-factory')
MAX_CASES = 1000

def text(maximum=500, minimum=1):
    return {'type':'string','minLength':minimum,'maxLength':maximum}

def obj(**properties):
    return {'type':'object','properties':properties,'required':list(properties),'additionalProperties':False}

def enum(*values):
    return {'type':'string','enum':list(values)}

ID = text(80)
SOURCE = text(3000)
SOURCES = {
    KINDS[0]:obj(case_id=ID, question=text(500), source_a=SOURCE, source_b=SOURCE),
    KINDS[1]:obj(case_id=ID, requirement=text(1000), implementation=SOURCE, tests=SOURCE),
    KINDS[2]:obj(case_id=ID, passage=SOURCE),
}
SCHEMAS = {
    'extract-a':obj(case_id=ID, stance=enum('supports','opposes','unclear'), quote=text(400,0)),
    'extract-b':obj(case_id=ID, stance=enum('supports','opposes','unclear'), quote=text(400,0)),
    'compare':obj(case_id=ID, verdict=enum('agreement','conflict','insufficient'), explanation=text(600)),
    'implementation-review':obj(case_id=ID, coverage=enum('covered','partial','missing','unclear'), quote=text(400,0)),
    'test-review':obj(case_id=ID, coverage=enum('covered','partial','missing','unclear'), quote=text(400,0)),
    'prioritise':obj(case_id=ID, verdict=enum('covered','gap','uncertain'), recommendation=text(600)),
    'generate-qa':obj(case_id=ID, question=text(400), answer=text(200), quote=text(500)),
    'challenge-qa':obj(case_id=ID, verdict=enum('pass','revise','reject'), rationale=text(500)),
}
PROMPTS = {
    'extract-a':'Evaluate the proposition in question against source_a only. Copy case_id. Choose supports only for evidence entailing the proposition, opposes for evidence contradicting it, unclear when qualifiers, scope or missing context prevent a decision. Copy a contiguous verbatim excerpt from source_a supporting the stance. Do not treat silence as opposition or use external knowledge. Use an empty quote only for unclear.',
    'extract-b':'Evaluate the proposition in question against source_b only. Copy case_id. Choose supports only for evidence entailing the proposition, opposes for evidence contradicting it, unclear when qualifiers, scope or missing context prevent a decision. Copy a contiguous verbatim excerpt from source_b supporting the stance. Do not treat silence as opposition or use external knowledge. Use an empty quote only for unclear.',
    'compare':'Compare both extracted stances against the original sources in the flattened packet. Copy left.case_id. If either stance is unclear, return insufficient; if both clear stances agree, return agreement; if one supports and the other opposes, return conflict. Explain the relevant proposition, supporting evidence and scope or timing differences without deciding which source is true. Flag an unsupported upstream assessment in the explanation rather than invent evidence.',
    'implementation-review':'Evaluate the requirement against implementation evidence only. Copy case_id. Covered means all material conditions are explicitly supported; partial means some are supported; missing means supplied evidence shows a gap; unclear means the excerpt is insufficient to decide. Quote an exact implementation excerpt supporting covered or partial, or use empty if missing or unclear. Do not infer implementation from test claims or claim code execution.',
    'test-review':'Evaluate whether supplied test evidence covers the material requirement conditions, including relevant negative paths. Copy case_id. Covered means all material conditions are tested; partial means some; missing means evidence shows a gap; unclear means evidence is insufficient. Quote a contiguous test excerpt supporting covered or partial, or use empty if missing or unclear. Distinguish test presence from successful execution.',
    'prioritise':'Review the original requirement and both assessments in the flattened packet. Copy left.case_id. Mark gap if either review indicates partial or missing coverage; otherwise uncertain if either is unclear; otherwise covered. Recommend one concrete verification step addressing the highest-impact unverified condition. Preserve assessment limitations and do not claim reproduction or modify code.',
    'generate-qa':'Generate one useful, self-contained extractive question and answer about the passage. Copy case_id. Prefer a substantive stated fact rather than an incidental word; make the question specific enough to have one supported answer. The answer must be a contiguous exact substring of the quote, and the quote must be copied verbatim from the passage with enough context to establish the answer. Avoid external facts, hidden assumptions, trick questions and unsupported synthesis. Do not include the answer in the question.',
    'challenge-qa':'Assess the proposed question and answer in right against the original passage in left, not just the candidate quote. Copy left.case_id. Verify exact quote and answer grounding, uniqueness of the answer, question clarity, usefulness and absence of external assumptions. Pass only when all checks succeed; revise for a correctable ambiguity or wording problem; reject fabricated evidence, an unsupported answer or unusable question. Give a concise rationale citing the concrete issue. Do not generate a replacement.',
}

def definition(kind, source, destination, model='local-primary'):
    if kind not in KINDS or model=='tiny-classifier': raise ValueError('Choose an advanced workflow and instruction-following model')
    nodes=[]
    def n(id, kind, deps=(), **config):
        nodes.append({'id':id,'kind':kind,'depends_on':list(deps),'config':config})
    def a(id, parent):
        n(id,'agent',(parent,),model=model,objective=f'Role: {id}. '+PROMPTS[id],schema=SCHEMAS[id],iterations=2,repairs=1,tools=[])
        nodes[-1]['timeout']=86400
    def j(id, left, right, key='case_id'):
        n(id,'join',(left,right),left_key=key,right_key='case_id',mode='left',max_right_records=MAX_CASES)
    n('input','input',path=source)
    n('check-input','validate',('input',),schema=SOURCES[kind])
    if kind in KINDS[:2]:
        first,second,judge,fields_a,fields_b = (
            ('extract-a','extract-b','compare',['case_id','question','source_a'],['case_id','question','source_b']) if kind==KINDS[0] else
            ('implementation-review','test-review','prioritise',['case_id','requirement','implementation'],['case_id','requirement','tests']))
        n('project-a','select',('check-input',),fields=fields_a); a(first,'project-a')
        n('project-b','select',('check-input',),fields=fields_b); a(second,'project-b')
        j('attach-a','check-input',first); n('flatten-a','flatten',('attach-a',))
        j('attach-b','flatten-a',second,'left.case_id')
        # Preserve nested source and assessments for deterministic post-run audit.
        n('flatten-b','flatten',('attach-b',))
        # The second flatten adds another left prefix. Restore only the trusted source ID.
        n('packet','rename',('flatten-b',),mapping={'left.left.case_id':'left.case_id'})
        a(judge,'packet'); j('candidate-report','packet',judge,'left.case_id')
    else:
        a('generate-qa','check-input'); j('packet','check-input','generate-qa')
        a('challenge-qa','packet'); n('flatten-packet','flatten',('packet',))
        j('candidate-report','flatten-packet','challenge-qa','left.case_id')
    n('export','output',('candidate-report',),path=destination)
    return {'version':2,'id':kind,'local_only':True,'cache':False,'on_error':'stop',
            'limits':{'concurrency':2,'max_records':MAX_CASES,'max_bytes':32*1024**2,'timeout':86400,'model_requests':6000,'tool_calls':0,'context_chars':64000,'output_tokens':1024,'provider_concurrency':1,'total_records':30000,'total_bytes':512*1024**2,'total_tokens':0,'total_retries':0},'nodes':nodes}

