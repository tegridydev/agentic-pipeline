"""Domain-specific candidate exports after the independent audit, never automatic approval."""
from collections import Counter
from hashlib import sha256
from ..contracts import canonical
from .campaigns import audit_rows


def report(kind, source, output):
    checked=audit_rows(kind,source,output)
    counts=Counter(r['review']['verdict'] for r in checked)
    # Retain rejected and revise records; only pass candidates feed derived views.
    passed=[r for r in checked if r['review']['verdict']=='pass']
    derived={}
    if kind=='knowledge-graph-construction':
        nodes={}; edges=[]
        def node(label):
            key=sha256(label.encode()).hexdigest(); nodes[key]={'id':key,'label':label}; return key
        for row in passed:
            for claim in row['candidate']['claims']:
                edges.append({'source':node(claim['subject']),'target':node(claim['object']), 'predicate':claim['predicate'],'polarity':claim['polarity'], 'quote':claim['quote'],'document_id':row['source']['document_id'],'case_id':row['source']['case_id'],'source_sha256':row['source_sha256']})
        derived={'nodes':list(nodes.values()),'assertions':edges,'identity_policy':'Exact literal labels only; not verified real-world identity.'}
    elif kind=='market-intelligence-observatory':
        groups=Counter((r['source']['published_date'][:7],r['candidate']['event_type']) for r in passed)
        derived={'report_counts':[{'publication_period':p,'event_type':t,'reports':n} for (p,t),n in sorted(groups.items())], 'note':'Report counts, not unique events or market growth.'}
    elif kind=='research-discovery-engine':
        groups=Counter(r['candidate']['theme'] for r in passed if r['candidate']['relevance']=='include')
        derived={'included_theme_counts':dict(groups),'candidate_hypotheses':[{'paper_id':r['source']['paper_id'],'hypothesis':r['candidate']['hypothesis']} for r in passed if r['candidate']['relevance']=='include' and r['candidate']['hypothesis']], 'note':'Counts describe retrieved passages, not literature completeness or novelty.'}
    elif kind=='digital-archive-intelligence':
        derived={'catalogue':[dict(r['candidate'],original_path=r['source']['original_path'],source_sha256=r['source_sha256']) for r in passed], 'note':'Dates are verbatim, not normalised chronology.'}
    elif kind=='repository-intelligence':
        derived={'findings':[dict(f,path=r['source']['path'],case_id=r['source']['case_id'],source_sha256=r['source_sha256']) for r in passed for f in r['candidate']['findings']]}
    elif kind=='technical-documentation-factory':
        derived={'sections':[r['candidate'] for r in passed], 'note':'Draft documentation only; no files replaced.'}
    elif kind=='multilingual-localisation':
        derived={'segments':[r['candidate'] for r in passed], 'note':'Candidate translations; not approved translation memory.'}
    elif kind=='intelligent-schema-harmonisation':
        derived={'proposed_mappings':[r['candidate'] for r in passed if r['candidate']['decision']=='map']}
    elif kind=='universal-entity-resolution':
        derived={'proposed_pairs':[r['candidate'] for r in passed if r['candidate']['decision']=='match'], 'note':'No transitive merging or canonical identity assertions.'}
    elif kind=='business-opportunity-intelligence':
        derived={'review_queue':[dict(r['candidate'],contact_eligibility='not_assessed') for r in passed if r['candidate']['fit'] in ('strong','possible')]}
    return {'workflow':kind,'cases':len(checked),'verdicts':dict(counts),'mechanical_audit':'passed','human_review':'required','derived':derived,'records':checked}


def localisation_bundle(source, output):
    """Reassemble one explicitly reviewed shard; callers must approve publication."""
    from .contracts import require
    checked=audit_rows('multilingual-localisation',source,output)
    locales={r['source']['locale'] for r in checked}; require(len(locales)==1,'One locale per resource bundle required')
    resource={}
    for row in checked:
        require(row['review']['verdict']=='pass','Non-pass translation prevents resource assembly')
        key=row['source']['resource_key'];require(key not in resource,'Duplicate resource key')
        resource[key]=row['candidate']['translation']
    return resource
