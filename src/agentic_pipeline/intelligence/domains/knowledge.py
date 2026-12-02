"""Archives, knowledge graph assertions and research screening."""
from ..contracts import Spec, ID, SOURCE, obj, text, enum, array, require, quote, evidence


def check_archive(s,c):
    require(c['document_id']==s['document_id'],'Archive document ID changed')
    evidence(c['evidence'],s['passage'])
    if c['date_text']: quote(c['date_text'],s['passage'])
    for name in c['people'] + c['organisations']: quote(name,s['passage'])


def check_graph(s,c):
    require(c['document_id']==s['document_id'],'Graph document ID changed')
    for claim in c['claims']:
        evidence(claim['quote'],s['passage'])
        # Literal endpoint mentions only in v1; aliases are separate review work.
        require(claim['subject'] in claim['quote'] and claim['object'] in claim['quote'],'Graph endpoint not in quoted evidence')


def check_research(s,c):
    require(c['paper_id']==s['paper_id'] and c['evidence_level']==s['evidence_level'],'Research provenance changed')
    evidence(c['quote'],s['passage'],empty=c['relevance']!='include')
    require(s['publication_status']!='retracted' or c['relevance']!='include','Retracted source cannot support included findings')


SPECS=(
    Spec('digital-archive-intelligence','Digital archive intelligence',
         obj(case_id=ID,document_id=ID,passage=SOURCE,original_path=text(512)),
         obj(case_id=ID,document_id=ID,title=text(300),document_type=enum('letter','report','notes','record','other','unknown'),date_text=text(80,0),people=array(text(120),5),organisations=array(text(120),5),subjects=array(text(120),5),evidence=text(500)),
         'Catalogue the supplied passage for archival discovery. Copy case_id and document_id. Use a descriptive title based on the text, choose the most supported document_type, and extract up to five explicit people, organisations and relevant subjects per field. Copy a date exactly as written only when clearly associated with this document; otherwise use an empty date_text. Distinguish document date from dates mentioned within it. Supply a contiguous exact evidence excerpt, at least 12 non-padding characters, that supports the catalogue entry. Do not invent relationships, authors or chronology.',
         'Compare title, type, date, names and subjects against the original passage. Verify that the date actually describes the document and names are explicitly present. Do not accept a catalogue entry merely because it is plausible.',check_archive,
         dict(case_id='A-001',document_id='doc-1',passage='Meeting notes, 2 March 2024: Ada discussed the archive project.',original_path='records/notes.txt'),
         dict(case_id='A-001',document_id='doc-1',title='Archive project meeting',document_type='notes',date_text='2 March 2024',people=['Ada'],organisations=[],subjects=['archive project'],evidence='Ada discussed the archive project.')),
    Spec('knowledge-graph-construction','Knowledge graph construction',
         obj(case_id=ID,document_id=ID,passage=SOURCE),
         obj(case_id=ID,document_id=ID,claims=array(obj(subject=text(120),predicate=text(100),object=text(120),polarity=enum('asserted','denied','uncertain'),quote=text(500)),4)),
         'Extract up to four distinct relations explicitly asserted in the passage. Copy case_id and document_id. Choose concise subject, predicate and object; both endpoints must appear literally in the same contiguous exact quote of at least 12 non-padding characters. Classify polarity as asserted, denied or uncertain, preserving qualifiers and scope. Avoid inferred links, duplicate relations, pronoun guesses and relationships merely suggested by co-occurrence. Return empty claims if no explicit relation is supported. Example: Cedar uses CSV for exports. supports Cedar / uses / CSV / asserted.',
         'For every claim, verify that both endpoints and the predicate are supported by the quote in its surrounding context. Check polarity, negation, direction, attribution and qualifiers. Co-occurrence does not imply a relationship. Treat the graph as source assertions, not independently established facts.',check_graph,
         dict(case_id='G-001',document_id='doc-2',passage='Atlas uses SQLite for storage.'),
         dict(case_id='G-001',document_id='doc-2',claims=[dict(subject='Atlas',predicate='uses',object='SQLite',polarity='asserted',quote='Atlas uses SQLite for storage.')])),
    Spec('research-discovery-engine','Research discovery engine',
         obj(case_id=ID,paper_id=ID,question=text(1000),passage=SOURCE,evidence_level=enum('abstract','full-text-excerpt'),publication_status=enum('published','preprint','retracted','unknown')),
         obj(case_id=ID,paper_id=ID,evidence_level=enum('abstract','full-text-excerpt'),relevance=enum('include','exclude','uncertain'),method=text(500,0),finding=text(600,0),limitations=text(600),theme=text(160),quote=text(500,0),hypothesis=text(600,0)),
         'Screen the supplied passage against the research question. Copy case_id, paper_id and evidence_level exactly. Use include for relevant non-retracted evidence, exclude for irrelevant or retracted work, uncertain when relevance cannot be established. Extract only reported methods and results; leave method or finding empty if absent. Preserve sample sizes, comparison conditions and caveats when stated. Quote a contiguous excerpt of at least 12 non-padding characters for included evidence. Identify a concise theme, state limitations of the available excerpt and publication status, and propose a falsifiable follow-up hypothesis only when supported; otherwise leave it empty. Never present a hypothesis as a finding or claim novelty or literature completeness.',
         'Verify relevance to the question and publication status. Reject inclusion of retracted evidence. Check methodology and findings against the passage; identify unsupported extrapolation, abstract-only limitations, and confusion between results and candidate hypotheses.',check_research,
         dict(case_id='R-001',paper_id='paper-1',question='How does routing affect local inference?',passage='The synthetic study compared routing with direct inference on 100 tasks.',evidence_level='abstract',publication_status='preprint'),
         dict(case_id='R-001',paper_id='paper-1',evidence_level='abstract',relevance='include',method='Compared routing and direct inference.',finding='',limitations='Abstract only; no results supplied.',theme='model routing',quote='compared routing with direct inference on 100 tasks',hypothesis='Test whether routing improves exact-match accuracy under equal budgets.')),
)
