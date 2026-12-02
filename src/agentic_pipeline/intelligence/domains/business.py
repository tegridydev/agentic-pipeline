"""Read-only commercial intelligence; observed evidence is separate from inference."""
from datetime import date
from ..contracts import Spec, ID, SOURCE, obj, text, enum, require, quote, evidence


def check_opportunity(s,c):
    require(c['business_id']==s['business_id'], 'Business ID changed')
    evidence(c['evidence'],s['public_snapshot'],empty=c['fit'] in ('none','uncertain'))


def check_market(s,c):
    try: valid_date=date.fromisoformat(s['published_date']).isoformat()==s['published_date']
    except ValueError: valid_date=False
    require(valid_date,'Publication date must be YYYY-MM-DD')
    require(c['source_id']==s['source_id'] and c['published_date']==s['published_date'],'Market provenance changed')
    evidence(c['evidence'],s['article'],empty=c['event_type']=='unknown')
    if c['company']: quote(c['company'],s['article'])
    if c['event_date']:
        quote(c['event_date'],s['article'])


SPECS=(
    Spec('business-opportunity-intelligence','Business opportunity intelligence',
         obj(case_id=ID,business_id=ID,service_profile=text(1500),public_snapshot=SOURCE),
         obj(case_id=ID,business_id=ID,fit=enum('strong','possible','none','uncertain'),evidence=text(500,0),opportunity=text(600),unknowns=text(600),intro_draft=text(1000,0)),
         'Compare service_profile with observable business operations in public_snapshot. Copy case_id and business_id. Use strong only for direct evidence of relevant need, possible for plausible fit based on observed operations, none for clear mismatch and uncertain for insufficient information. Quote a contiguous exact excerpt of at least 12 non-padding characters for positive fit. Describe a potential discussion topic, distinguish it from actual demand, and identify unknown budget, current supplier, consent and purchasing intent. For appropriate positive fit, draft a short factual introduction with a low-pressure question; otherwise leave intro_draft empty. Never infer consent, expose personal data, claim a vulnerability, perform contact lookup or send messages.',
         'Check relevance to the service profile and whether observed evidence supports the fit rating. Flag speculative buying intent, invented business needs, vulnerability claims, deceptive personalisation or inferred consent. Drafts are for human review only.',check_opportunity,
         dict(case_id='B-001',business_id='org-1',service_profile='Website maintenance for small organisations',public_snapshot='Example business operates an online booking website.'),
         dict(case_id='B-001',business_id='org-1',fit='possible',evidence='operates an online booking website',opportunity='Discuss website maintenance.',unknowns='Current supplier and interest unknown.',intro_draft='Would you be open to a chat about website maintenance?')),
    Spec('market-intelligence-observatory','Market intelligence observatory',
         obj(case_id=ID,source_id=ID,published_date=text(32),article=SOURCE,sector=text(160)),
         obj(case_id=ID,source_id=ID,published_date=text(32),event_type=enum('launch','funding','acquisition','expansion','regulation','other','unknown'),event_date=text(80,0),company=text(160,0),topic=text(160),evidence=text(500,0),interpretation=text(600),counterevidence=text(600)),
         'Extract the single most material reported event relevant to the sector. Copy case_id, source_id and published_date exactly. Select the event_type from the schema; use unknown when no qualifying event exists. Copy company and event_date verbatim only when explicitly associated with the event, otherwise leave them empty. Do not substitute publication date for event date. Provide a contiguous exact evidence excerpt of at least 12 non-padding characters for known events, a concise topic, interpretation and counterevidence or limitations. Distinguish announcements from completed actions, reported facts from interpretation and media coverage from market growth.',
         'Verify the event type, company attribution and temporal context against the article. Flag future plans described as completed events, duplicated or speculative conclusions, and any unsupported claims about adoption, investment or market growth.',check_market,
         dict(case_id='M-001',source_id='news-1',published_date='2026-06-01',article='Example Corp launched a local processing tool on 1 June.',sector='software'),
         dict(case_id='M-001',source_id='news-1',published_date='2026-06-01',event_type='launch',event_date='1 June',company='Example Corp',topic='local processing',evidence='Example Corp launched a local processing tool on 1 June.',interpretation='New local processing offering.',counterevidence='No adoption figures supplied.')),
)
