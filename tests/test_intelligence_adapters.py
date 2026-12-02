"""Adapter and approval tests for the first functional intelligence suite."""
import json
from pathlib import Path
import pytest
from agentic_pipeline import PipelineError
from agentic_pipeline.intelligence.adapters import (localisation_records, source_records, document_records, entity_candidates, write_rows)
from agentic_pipeline.intelligence.mapping import compile_mapping, transform
from agentic_pipeline.intelligence.domains.language import validate_syntax
from agentic_pipeline.intelligence.catalog import SPECS, definition
from agentic_pipeline.intelligence.campaigns import prepare
from agentic_pipeline.intelligence.reporting import localisation_bundle
from agentic_pipeline.workflows import plan, OBJECTIVES
from agentic_pipeline.contracts import Pipeline
from test_intelligence import execute


def test_localisation_preparation_and_assembly(tmp_path):
    src=tmp_path/'resource.json';src.write_text('{"welcome":"Welcome, {name}."}')
    items=list(localisation_records(src,'fr'));assert items[0]['resource_key']=='welcome'
    assert items[0]['case_id']==list(localisation_records(src,'fr'))[0]['case_id']
    with pytest.raises(PipelineError):validate_syntax('{count, plural, one {one} other {many}}')
    src.write_text('{"nested":{"a":"b"}}')
    with pytest.raises(PipelineError):list(localisation_records(src,'fr'))
    source,output,_=execute(tmp_path,'multilingual-localisation',1)
    assert localisation_bundle(source,output)=={'welcome':'Bienvenue, {name}.'}


def test_source_index_never_imports(tmp_path):
    folder=tmp_path/'project';folder.mkdir();(folder/'test.py').write_text('raise RuntimeError("never execute")\n\ndef total(items):\n    return sum(items)\n')
    assert list(source_records(tmp_path,'project','repository-intelligence'))[0]['context'].startswith('Lines')
    docs=list(source_records(tmp_path,'project','technical-documentation-factory'))
    assert docs[0]['symbol']=='total' and len(docs)==1
    assert 'return sum(items)' in docs[0]['excerpt']


def test_document_chunks(tmp_path):
    folder=tmp_path/'archive';folder.mkdir();(folder/'a.md').write_text('x'*7000)
    records=list(document_records(tmp_path,'archive','digital-archive-intelligence'))
    assert list(map(lambda x:len(x['passage']),records))==[6000,1000]
    assert len({r['case_id'] for r in records})==2 and len({r['document_id'] for r in records})==1


def test_entity_blocking_and_limits(tmp_path):
    path=tmp_path/'entities.jsonl';data=[dict(record_id=str(i),name='Example Org',authority_id='registry:1',description='Synthetic') for i in range(3)]
    path.write_text(''.join(json.dumps(r)+'\n' for r in data))
    result=list(entity_candidates(path));assert len(result)==3
    assert len({r['case_id'] for r in result})==3
    with pytest.raises(PipelineError):list(entity_candidates(path,max_block=2))
    path.write_text(json.dumps(data[0])+'\n'+json.dumps(data[0])+'\n')
    with pytest.raises(PipelineError):list(entity_candidates(path))


def test_mapping_strict_operations():
    mapping=compile_mapping([{'source':'revenue','target':'value','operation':'decimal'},{'source':'quantity','target':'n','operation':'integer'}])
    assert transform({'revenue':'0.100','quantity':'42'},mapping)=={'value':'0.100','n':42}
    for invalid in (True,1.5,'1e9'):
        with pytest.raises(PipelineError):transform({'revenue':invalid,'quantity':1},mapping)
    with pytest.raises(PipelineError):compile_mapping([{'source':'x','target':'y','operation':'python'}])
    with pytest.raises(PipelineError):compile_mapping([{'source':'a','target':'y','operation':'identity'},{'source':'b','target':'y','operation':'identity'}])


def test_atomic_no_overwrite(tmp_path):
    def broken():
        yield {'a':1};raise PipelineError('failure')
    with pytest.raises(PipelineError):write_rows(tmp_path,'output/new.jsonl',broken())
    assert not (tmp_path/'output/new.jsonl').exists()
    assert not list((tmp_path/'output').glob('.intelligence-*'))
    assert write_rows(tmp_path,'output/new.jsonl',[{'a':1}])['records']==1
    with pytest.raises(PipelineError):write_rows(tmp_path,'output/new.jsonl',[{'a':2}])
    assert json.loads((tmp_path/'output/new.jsonl').read_text())=={'a':1}


@pytest.mark.parametrize('kind',SPECS)
def test_guided_plan(kind):
    spec=SPECS[kind];assert OBJECTIVES[spec.title]==kind
    graph=plan({'path':'input/source.jsonl'},spec.title,'output/result.jsonl',model='local-primary',name=kind)
    assert graph.snapshot()==Pipeline.parse(definition(kind,'input/source.jsonl','output/result.jsonl')).snapshot()
    with pytest.raises(PipelineError):plan({'path':'input/source.csv'},spec.title,'output/result.jsonl',model='local-primary')
    with pytest.raises(PipelineError):plan({'path':'input/source.jsonl'},spec.title,'output/result.jsonl')


def test_terminal_intelligence_menu(tmp_path,monkeypatch):
    from agentic_pipeline import terminal
    from agentic_pipeline.setup import initialise
    from agentic_pipeline.templates import TEMPLATE_NAMES
    from test_terminal import answers
    initialise(tmp_path)
    (tmp_path/'input/resources.jsonl').write_text(json.dumps(SPECS['multilingual-localisation'].sample)+'\n')
    (tmp_path/'models.json').write_text(json.dumps({'local-primary':{'base_url':'http://127.0.0.1:11434','model':'fixture','external':False,'structured':True}}))
    # Existing choices remain in place; append a nested domain catalogue.
    answers(monkeypatch,str(len(TEMPLATE_NAMES)+2),'1','1','1','output/localised.jsonl','2','pipelines/localisation.json')
    terminal.Session(tmp_path,terminal.Console(),{}).quick()
    assert (tmp_path/'pipelines/localisation.json').is_file()
    assert not (tmp_path/'output/localised.jsonl').exists()
