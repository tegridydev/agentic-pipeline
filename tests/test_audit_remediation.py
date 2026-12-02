"""Regression coverage for the independently reported data and transport issues."""
import asyncio
import csv
import errno
import io
import json
import os
import sqlite3
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from agentic_pipeline import Engine, Pipeline
from agentic_pipeline.contracts import ConfigError, PipelineError, TransientError, parse_json
from agentic_pipeline.documents import read_documents
from agentic_pipeline.durability import publish_new
from agentic_pipeline.intelligence.contracts import evidence
from agentic_pipeline.intelligence.domains.language import structural_tokens, ordered_tokens
from agentic_pipeline.json_stream import records
from agentic_pipeline.providers import Model, OpenAICompatible
from agentic_pipeline.security import csv_safe
from agentic_pipeline.storage import Artifact, Store
from agentic_pipeline.storage_maintenance import reclaim_temporary
from agentic_pipeline.validation_primitives import hex_digest, identifier, sql_identifier, utc_clock


def node(name, kind, config=None, deps=(), **options):
    return dict(id=name, kind=kind, config=config or {}, depends_on=list(deps), **options)


def run(engine, *nodes, **options):
    return asyncio.run(engine.run(Pipeline.parse(dict(id='audit', nodes=list(nodes), **options))))


def rows(engine, result, name):
    descriptor=next(n['artifact'] for n in result['nodes'] if n['id']==name)
    return list(engine.store.records(Artifact(**json.loads(descriptor))))


def test_csv_roundtrip_and_formula_safety(tmp_path):
    (tmp_path/'data.csv').write_text('zeta,alpha\n-12.50,+5\n-,=1+1\n', encoding='utf-8')
    e=Engine(tmp_path)
    try:
        for mode,expected in [('spreadsheet',"'=1+1"),('lossless','=1+1')]:
            out=f'output/{mode}.csv'
            result=run(e,node('load','input',{'path':'data.csv'}),node('write','output',{'path':out,'csv_mode':mode},['load']))
            assert result['status']=='completed'
            with (tmp_path/out).open(newline='') as f:
                assert list(csv.reader(f))==[['zeta','alpha'],['-12.50','+5'],['-',expected]]
    finally: e.close()


@pytest.mark.parametrize('value',['=2+3','+2+3','-2+3','＠SUM(A1)','\t123','\u200b-1'])
def test_csv_formula_defences_remain(value):
    assert csv_safe(value)=="'"+value


def test_sparse_csv(tmp_path):
    e=Engine(tmp_path)
    try:
        result=run(e,node('load','input',{'format':'inline','records':[{'a':1},{'b':2,'a':3}]}),node('write','output',{'path':'output/sparse.csv'},['load']))
        assert result['status']=='completed'
        with (tmp_path/'output/sparse.csv').open(newline='') as f:
            assert list(csv.reader(f))==[['a','b'],['1',''],['3','2']]
    finally: e.close()


def test_csv_quarantine_large_field_and_safe_diagnostic(tmp_path):
    (tmp_path/'data.csv').write_text('a,b\n1,2\nbad\n'+('x'*140000)+',4\n')
    e=Engine(tmp_path)
    try:
        strict=run(e,node('load','input',{'path':'data.csv'}))
        assert strict['status']=='failed'
        assert any(json.loads(v['detail']).get('message')=='Malformed row' for v in e.store.events(strict['id']))
        result=run(e,node('load','input',{'path':'data.csv','on_invalid_record':'quarantine'}))
        assert result['status']=='completed_with_errors'
        assert len(rows(e,result,'load'))==2
        assert len(e.store.dead_letters(result['id']))==1
    finally: e.close()


def test_jsonl_quarantine_surrogate(tmp_path):
    (tmp_path/'data.jsonl').write_text('{"x":1}\n{"x":"\\ud800"}\n{"x":2}\n')
    e=Engine(tmp_path)
    try:
        result=run(e,node('load','input',{'path':'data.jsonl','on_invalid_record':'quarantine'}))
        assert result['status']=='completed_with_errors'
        assert rows(e,result,'load')==[{'x':1},{'x':2}]
        assert len(e.store.dead_letters(result['id']))==1
        with pytest.raises(ConfigError):parse_json('"\\ud800"')
    finally: e.close()


@pytest.mark.parametrize('policy,expected',[('exact',0),('string',1),('integer',1)])
def test_join_explicit_types_and_diagnostic(tmp_path,policy,expected):
    e=Engine(tmp_path)
    try:
        result=run(e,node('left','input',{'format':'inline','records':[{'id':'1'}]}),node('right','input',{'format':'inline','records':[{'id':1}]}),node('join','join',{'left_key':'id','right_key':'id','key_type':policy},['left','right']))
        assert result['status']=='completed' and len(rows(e,result,'join'))==expected
        assert bool([v for v in e.store.events(result['id']) if v['event']=='join.no_matches'])==not_matches(expected)
        if not expected:
            required=run(e,node('left','input',{'format':'inline','records':[{'id':'1'}]}),node('right','input',{'format':'inline','records':[]}),node('join','join',{'left_key':'id','right_key':'id','require_matches':True},['left','right']))
            assert required['status']=='failed'
    finally:e.close()


def not_matches(expected):
    return expected==0


def test_sqlite_blob(tmp_path):
    with sqlite3.connect(tmp_path/'source.sqlite') as db:
        db.execute('CREATE TABLE records(value BLOB)')
        db.execute('INSERT INTO records VALUES(?)',(b'\x00\xff',))
    e=Engine(tmp_path)
    try:
        result=run(e,node('load','input',{'path':'source.sqlite'}))
        assert result['status']=='completed'
        assert rows(e,result,'load')==[{'value':{'$sqlite_blob_base64':'AP8='}}]
    finally:e.close()


def test_office_fidelity():
    buffer=io.BytesIO()
    w='http://schemas.openxmlformats.org/wordprocessingml/2006/main'
    with zipfile.ZipFile(buffer,'w') as z:
        z.writestr('word/document.xml',f'<w:document xmlns:w="{w}"><w:body><w:p><w:r><w:t>Name</w:t><w:tab/><w:t>Qty</w:t><w:br/><w:t>Second line</w:t></w:r></w:p></w:body></w:document>')
    assert list(read_documents(buffer,'docx',2**20))[0]['text']=='Name\tQty\nSecond line'
    buffer=io.BytesIO()
    s='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    r='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    p='http://schemas.openxmlformats.org/package/2006/relationships'
    with zipfile.ZipFile(buffer,'w') as z:
        z.writestr('xl/workbook.xml',f'<workbook xmlns="{s}" xmlns:r="{r}"><sheets><sheet name="Ten" r:id="ten"/><sheet name="Two" r:id="two"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels',f'<Relationships xmlns="{p}"><Relationship Id="two" Type="{r}/worksheet" Target="worksheets/sheet2.xml"/><Relationship Id="ten" Type="{r}/worksheet" Target="worksheets/sheet10.xml"/></Relationships>')
        for num in (2,10):z.writestr(f'xl/worksheets/sheet{num}.xml',f'<worksheet xmlns="{s}"><sheetData><row r="1"><c r="A1"><f>1+1</f><v>2</v></c></row></sheetData></worksheet>')
    result=list(read_documents(buffer,'xlsx',2**20))
    assert [row['sheet_name'] for row in result]==['Ten','Two']
    assert result[0]['formulas']['A1']['formula']=='1+1'
    assert result[0]['formulas']['A1']['cached_value']=='2'
    assert result[0]['formulas']['A1']['evaluated'] is False


def test_large_json_record_and_unicode():
    source=json.dumps([{'s':'x'*5000000},42],separators=(',',':'))
    assert list(records(io.StringIO(source),max_chars=len(source),chunk_size=1024))==[{'s':'x'*5000000},42]
    with pytest.raises(ConfigError):list(records(io.StringIO('["\\ud800"]'),max_chars=100,chunk_size=2))


def test_structural_validators_and_token_order():
    assert hex_digest('a'*64) and not hex_digest('A'*64)
    assert identifier('alpha-1') and not identifier('1alpha')
    assert sql_identifier('_abc') and not sql_identifier('table-name')
    assert utc_clock('09:01') and not utc_clock('24:00')
    assert structural_tokens('{name} %08d <a title="x>y">%s</a>')==['{name}','%08d','<a title="x>y">','%s','</a>']
    assert ordered_tokens('%s %d')!=ordered_tokens('%d %s')
    with pytest.raises(PipelineError):structural_tokens('{name')
    with pytest.raises(PipelineError):evidence('e','Complete source evidence text')


def test_reclaim_only_recognised_temporary(tmp_path):
    s=Store(tmp_path)
    try:
        old=s.blobs/'.partial-old';old.write_bytes(b'partial');os.utime(old,(time.time()-100000,)*2)
        unknown=s.home/'unknown-temp';unknown.write_bytes(b'keep')
        assert reclaim_temporary(s)['removed_count']==0
        assert old.exists()
        assert reclaim_temporary(s,apply=True,offline_confirm=True)['removed_count']==1
        assert not old.exists() and unknown.exists()
    finally:s.close()


@pytest.mark.skipif(not os.sys.platform.startswith('linux'),reason='Linux exclusive rename fallback')
def test_atomic_publish_fallback(tmp_path,monkeypatch):
    def no_hardlink(*args):raise OSError(errno.EOPNOTSUPP,'fixture filesystem')
    monkeypatch.setattr(os,'link',no_hardlink)
    temp=tmp_path/'temporary';target=tmp_path/'final';temp.write_text('first')
    publish_new(temp,target)
    assert target.read_text()=='first' and not temp.exists()
    temp.write_text('second')
    with pytest.raises(FileExistsError):publish_new(temp,target)
    assert target.read_text()=='first'


class Trickle(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        self.send_response(200);self.send_header('Content-Length','100');self.end_headers()
        try:
            for _ in range(100):
                self.wfile.write(b' ');self.wfile.flush();time.sleep(.05)
        except OSError:pass


def test_provider_absolute_deadline_and_cancellation():
    server=ThreadingHTTPServer(('127.0.0.1',0),Trickle)
    server.daemon_threads=True
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    async def scenario():
        model=Model(f'http://127.0.0.1:{server.server_port}','fixture')
        provider=OpenAICompatible(model,timeout=.3)
        start=time.monotonic()
        with pytest.raises(TransientError):await provider.discover()
        assert time.monotonic()-start<1.5
        task=asyncio.create_task(OpenAICompatible(model,timeout=10).discover())
        await asyncio.sleep(.1);start=time.monotonic();task.cancel()
        with pytest.raises(asyncio.CancelledError):await task
        assert time.monotonic()-start<1.0
    try:asyncio.run(scenario())
    finally:server.shutdown();server.server_close();thread.join()


def test_agent_quarantine_and_ordered_concurrency(tmp_path):
    class Mock:
        def __init__(self):self.active=0;self.peak=0
        async def chat(self,messages,**kwargs):
            value=json.loads(messages[1]['content'])['untrusted_input']['n']
            self.active+=1;self.peak=max(self.peak,self.active)
            try:
                await asyncio.sleep(.005)
                return {'message':{'content': 'invalid' if value==2 else json.dumps({'n':value})}}
            finally:self.active-=1
    mock=Mock();e=Engine(tmp_path,providers={'fixture':mock})
    schema={'type':'object','properties':{'n':{'type':'integer'}},'required':['n']}
    cfg={'model':'fixture','objective':'Return the input number','schema':schema,'repairs':0}
    try:
        source=node('load','input',{'format':'inline','records':[{'n':n} for n in range(5)]})
        result=run(e,source,node('agent','agent',cfg,['load'],batch_size=2,record_errors='quarantine'))
        assert result['status']=='completed_with_errors'
        assert rows(e,result,'agent')==[{'n':n} for n in (0,1,3,4)]
        assert len(e.store.batch_rows(result['id'],'agent'))==3
        assert len(e.store.dead_letters(result['id']))==1
        source=node('load','input',{'format':'inline','records':[{'n':n} for n in (0,1,3,4)]})
        result=run(e,source,node('agent','agent',dict(cfg,record_concurrency=4),['load']),limits={'provider_concurrency':4})
        assert result['status']=='completed' and mock.peak>1
        assert rows(e,result,'agent')==[{'n':n} for n in (0,1,3,4)]
    finally:e.close()


def test_pinned_agent_record_cache_and_checkpoint_resume(tmp_path):
    from dataclasses import asdict
    digest='c'*64
    class OllamaFixture(BaseHTTPRequestHandler):
        calls=0
        current=digest
        def log_message(self,*args):pass
        def reply(self,data):
            raw=json.dumps(data).encode();self.send_response(200);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        def do_GET(self):
            assert self.path=='/api/tags'
            self.reply({'models':[{'name':'fixture:latest','size':1,'digest':type(self).current}]})
        def do_POST(self):
            assert self.path=='/api/chat'
            type(self).calls+=1
            data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            source=json.loads(data['messages'][1]['content'])['untrusted_input']
            self.reply({'message':{'content':json.dumps(source)},'done':True})
    server=ThreadingHTTPServer(('127.0.0.1',0),OllamaFixture)
    server.daemon_threads=True
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    model=Model(f'http://127.0.0.1:{server.server_port}','fixture',protocol='ollama',expected_digest=digest,require_local_model=True)
    schema={'type':'object','properties':{'n':{'type':'integer'}},'required':['n']}
    source=node('load','input',{'format':'inline','records':[{'n':n} for n in (1,2,1,3)]})
    cfg={'model':'fixture','objective':'Copy input','schema':schema,'cache_records':True}
    stage=node('agent','agent',cfg,['load'],batch_size=2,record_errors='quarantine')
    holder={}
    paused=False
    def observe(rid,nid,event):
        nonlocal paused
        if not paused and event=='node.batch_committed' and nid=='agent':
            paused=True;holder['engine'].store.control(rid,'pause')
    e=Engine(tmp_path,{'fixture':asdict(model)},on_event=observe);holder['engine']=e
    try:
        result=run(e,source,stage,cache=True)
        assert result['status']=='paused' and OllamaFixture.calls==2
        rid=result['id'];e.close();e=Engine(tmp_path,{'fixture':asdict(model)});holder['engine']=e
        result=asyncio.run(e.resume(rid))
        assert result['status']=='completed' and OllamaFixture.calls==3
        assert rows(e,result,'agent')==[{'n':n} for n in (1,2,1,3)]
        result=run(e,source,stage,cache=True)
        assert result['status']=='completed' and result['model_calls']==0 and OllamaFixture.calls==3
        OllamaFixture.current='d'*64
        result=run(e,source,stage,cache=True)
        assert result['status']=='failed' and OllamaFixture.calls==3
    finally:e.close();server.shutdown();server.server_close();thread.join()


def test_source_commit_must_match_packaged_bytes(tmp_path):
    import importlib.util
    import shutil
    import subprocess
    from pathlib import Path
    if not shutil.which('git'):pytest.skip('Git unavailable')
    script=Path(__file__).resolve().parents[1]/'tools/build_release.py'
    spec=importlib.util.spec_from_file_location('release_fixture',script)
    release=importlib.util.module_from_spec(spec);spec.loader.exec_module(release)
    root=tmp_path/'repo';root.mkdir()
    (root/'README.md').write_text('original\n')
    (root/'pyproject.toml').write_text('[project]\nversion="1.0.0"\n')
    def git(*args):return subprocess.check_output(['git','-C',str(root),*args],stderr=subprocess.DEVNULL).decode().strip()
    git('init');git('add','.');git('-c','user.email=fixture@example.invalid','-c','user.name=Fixture','commit','-m','fixture')
    commit=git('rev-parse','HEAD')
    first=tmp_path/'first.zip';release.build(root,first,commit)
    with zipfile.ZipFile(first) as archive:assert json.loads(archive.read(release.MANIFEST))['source_commit']==commit
    (root/'README.md').write_text('changed\n')
    with pytest.raises(ValueError,match='does not match'):release.build(root,tmp_path/'false.zip',commit)
    second=tmp_path/'second.zip';release.build(root,second)
    with zipfile.ZipFile(second) as archive:assert json.loads(archive.read(release.MANIFEST))['source_commit'] is None
