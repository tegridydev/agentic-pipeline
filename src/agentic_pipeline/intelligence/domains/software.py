"""Evidence-grounded static repository and documentation analysis."""
from ..contracts import Spec, ID, SOURCE, obj, text, enum, array, require, evidence


def check_repo(s,c):
    require(c['path']==s['path'], 'Repository path changed')
    for finding in c['findings']:
        evidence(finding['evidence'],s['excerpt'])


def check_docs(s,c):
    require(c['path']==s['path'] and c['symbol']==s['symbol'],'Documentation path or symbol changed')
    evidence(c['evidence'],s['excerpt'])


SPECS=(
    Spec('repository-intelligence','Repository intelligence',
         obj(case_id=ID,path=text(512),excerpt=SOURCE,context=text(1000,0)),
         obj(case_id=ID,path=text(512),summary=text(600),findings=array(obj(category=enum('architecture','reliability','security','tests','performance'),severity=enum('low','medium','high','unknown'),evidence=text(500),hypothesis=text(500),verification=text(500)),3)),
         'Review the read-only source excerpt and context for concrete architecture, reliability, security, testing or performance concerns. Copy path and case_id exactly. Summarise actual behaviour, then return at most three distinct candidate findings ordered by materiality. Each finding must include its category, severity justified by the observable impact, a contiguous exact evidence excerpt of at least 12 non-padding characters, a specific failure hypothesis and a safe verification step. Use unknown severity when impact is unclear. Distinguish static evidence from hypotheses; do not claim exploitability, measured performance or test execution. Return no findings when the excerpt is insufficient. Do not execute or modify code.',
         'Check each finding against the actual control flow and context. Challenge unreachable paths, missing assumptions, duplicate findings, overestimated severity and unsupported claims of exploitation, failed tests or measured slowdown. Recommend a concrete evidence check rather than speculative remediation.',check_repo,
         dict(case_id='P-001',path='src/demo.py',excerpt='def total(items):\n    return sum(items)\n',context='Synthetic sample'),
         dict(case_id='P-001',path='src/demo.py',summary='Computes a sum.',findings=[dict(category='tests',severity='low',evidence='return sum(items)',hypothesis='Empty input behaviour needs documentation.',verification='Check existing tests for empty input.')])),
    Spec('technical-documentation-factory','Technical documentation factory',
         obj(case_id=ID,path=text(512),symbol=text(160),excerpt=SOURCE,audience=text(300)),
         obj(case_id=ID,path=text(512),symbol=text(160),section=enum('tutorial','how-to','reference','explanation'),documentation=text(2500),evidence=text(500),limitations=text(600)),
         'Write one concise documentation section for the named symbol and audience using only the supplied excerpt. Copy case_id, path and symbol exactly. Choose reference for interface behaviour, explanation for design, how-to for a supported procedure, or tutorial for a demonstrable learning task. Describe observable inputs, outputs, errors, side effects and constraints when present. Use code examples only if directly supported by the excerpt. Include a contiguous exact supporting excerpt of at least 12 non-padding characters and state what cannot be established. Never invent commands, links, dependencies or behaviour.',
         'Verify that the documented symbol, signature, behaviour, errors and examples match the excerpt. Flag invented interfaces, guarantees, commands or dependencies and missing material limitations. Treat the output as a draft, never as authority to overwrite source documentation.',check_docs,
         dict(case_id='D-001',path='src/demo.py',symbol='total',excerpt='def total(items):\n    return sum(items)\n',audience='Python developers'),
         dict(case_id='D-001',path='src/demo.py',symbol='total',section='reference',documentation='`total(items)` returns the sum of items.',evidence='return sum(items)',limitations='No explicit type annotations.')),
)
