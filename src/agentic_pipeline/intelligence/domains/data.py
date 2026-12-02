"""Data integration proposals. AI cannot execute arbitrary mappings or merge records."""
from ..contracts import Spec, ID, SOURCE, obj, text, enum, require, quote


def check_mapping(s, c):
    require(c['source_field'] == s['source_field'] and c['target_field'] == s['target_field'], 'Unknown mapping field')
    quote(c['source_quote'], s['source_description'], empty=c['decision'] != 'map')
    quote(c['target_quote'], s['target_description'], empty=c['decision'] != 'map')
    require((c['decision'] == 'map') == (c['operation'] != 'none'), 'Mapping operation and decision disagree')


def check_entity(s, c):
    require(c['left_id'] == s['left_id'] and c['right_id'] == s['right_id'] and c['left_id'] != c['right_id'], 'Entity IDs differ')
    quote(c['left_quote'], s['left_record'], empty=c['decision'] == 'uncertain')
    quote(c['right_quote'], s['right_record'], empty=c['decision'] == 'uncertain')
    if s['left_authority_id'] and s['right_authority_id'] and s['left_authority_id'] != s['right_authority_id']:
        require(c['decision'] != 'match', 'Conflicting authoritative identifiers')


SPECS = (
    Spec('intelligent-schema-harmonisation', 'Intelligent schema harmonisation',
         obj(case_id=ID, source_field=text(128), target_field=text(128), source_description=SOURCE, target_description=SOURCE),
         obj(case_id=ID, source_field=text(128), target_field=text(128), decision=enum('map','reject','uncertain'), operation=enum('none','identity','strip','integer','decimal','lowercase'), source_quote=text(500,0), target_quote=text(500,0), rationale=text(500)),
         'Compare source_description and target_description for business meaning, data type, units, currency, precision, granularity and null semantics. Copy both field names and case_id. Map only when the meanings and conversion are compatible; select identity, strip, integer, decimal or lowercase only if justified by the descriptions. Reject known incompatibility; use uncertain for missing metadata. For reject or uncertain use operation none. Quote exact supporting text from both descriptions when mapping. Explain why the selected operation is safe or what remains unknown. Never emit code, SQL or approve execution.',
         'Check semantic equivalence before considering formatting. Challenge unit or currency mismatches, reporting periods, precision, null handling and lossy conversion; check that the operation is one of the allowed choices and appropriate. Never approve execution.', check_mapping,
         dict(case_id='S-001',source_field='client',target_field='name',source_description='Customer legal name as text',target_description='Customer legal name as text'),
         dict(case_id='S-001',source_field='client',target_field='name',decision='map',operation='strip',source_quote='Customer legal name',target_quote='Customer legal name',rationale='Same described meaning.')),
    Spec('universal-entity-resolution','Universal entity resolution',
         obj(case_id=ID,left_id=ID,right_id=ID,left_record=SOURCE,right_record=SOURCE,left_authority_id=text(160,0),right_authority_id=text(160,0)),
         obj(case_id=ID,left_id=ID,right_id=ID,decision=enum('match','non-match','uncertain'),left_quote=text(500,0),right_quote=text(500,0),rationale=text(500)),
         'Assess whether left_record and right_record describe the same real-world entity. Copy case_id, left_id and right_id. Compare authoritative identifiers first, then name, domain, location or other attributes supplied in the records. Conflicting nonempty authoritative identifiers prohibit a match. Shared name, parent company or similar spelling alone is insufficient. Choose match only with convincing evidence, non-match for clear conflicting identity, uncertain otherwise. Provide exact excerpts from each record supporting the decision and identify the strongest evidence or ambiguity. Never merge records.',
         'Challenge matches based solely on similar names, related organisations, stale addresses or shared ownership. Check authoritative identifier conflicts and whether quotes support the same identity rather than mere association. Require abstention when the evidence cannot distinguish alternatives.', check_entity,
         dict(case_id='E-001',left_id='a',right_id='b',left_record='Example Studio, registry 123',right_record='Example Studio Pty Ltd, registry 123',left_authority_id='registry:123',right_authority_id='registry:123'),
         dict(case_id='E-001',left_id='a',right_id='b',decision='match',left_quote='registry 123',right_quote='registry 123',rationale='Same supplied registry ID.')),
)
