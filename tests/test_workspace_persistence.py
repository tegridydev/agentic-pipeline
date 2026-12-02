import asyncio
from datetime import datetime, timezone
from pathlib import Path
import pytest
from agentic_pipeline import Engine, PipelineError
from agentic_pipeline.automation import Automations, next_due
from agentic_pipeline.workflows import plan
from agentic_pipeline.workspace_backup import backup, restore
from agentic_pipeline.setup import initialise

def epoch(y,m,d,h=0): return datetime(y,m,d,h,tzinfo=timezone.utc).timestamp()

def test_calendar_next_occurrence():
    assert next_due({'mode':'daily','at':'09:00'},epoch(2026,12,1,9))==epoch(2026,12,2,9)
    assert next_due({'mode':'weekly','at':'09:00','days':[0]},epoch(2026,12,1))==epoch(2026,12,7,9)

def test_daily_and_weekly_coalesce(tmp_path):
    a=Automations(tmp_path); p=plan({'format':'inline','records':[{'x':1}]},'Convert format','output/out.jsonl')
    try:
        a.add('daily',p,mode='daily',at='09:00',now=epoch(2026,12,1)); a.enable('daily',True)
        a.add('weekly',p,mode='weekly',at='09:00',days=[0],now=epoch(2026,12,1)); a.enable('weekly',True)
        a.tick(epoch(2026,12,2,8)); assert len(a.attempts())==1
        a.tick(epoch(2026,12,7,10)); assert len(a.attempts())==3
        a.tick(epoch(2026,12,7,10)); assert len(a.attempts())==3
    finally: a.close()

@pytest.mark.parametrize('at,days',[('24:00',[0]),('12:99',[0]),('12:00',[]),('12:00',[True]),('12:00',[7])])
def test_bad_calendar(tmp_path,at,days):
    a=Automations(tmp_path)
    try:
        with pytest.raises(PipelineError): a.add('bad',plan({'format':'inline','records':[{'x':1}]},'Convert format','output/out.jsonl'),mode='weekly',at=at,days=days)
    finally:a.close()

def test_modified_file_stability(tmp_path):
    folder=tmp_path/'input';folder.mkdir(); f=folder/'a.csv';f.write_text('x\n1\n')
    a=Automations(tmp_path)
    try:
        a.add('change',plan({'format':'inline','records':[{'x':1}]},'Convert format','output/out.jsonl'),mode='modified',folder='input',input_id='input'); a.enable('change',True)
        a.tick(1);assert not a.attempts()
        f.write_text('x\n22\n');a.tick(2);assert not a.attempts()
        a.tick(3);assert len(a.attempts())==1
        a.tick(4);assert len(a.attempts())==1
        f.write_text('x\n333\n');a.tick(5);a.tick(6);assert len(a.attempts())==2
    finally:a.close()

def completed_workspace(root):
    initialise(root); e=Engine(root)
    try:
        p=plan({'format':'inline','records':[{'x':1}]},'Convert format','output/result.jsonl')
        run=asyncio.run(e.run(p));e.store.memory_set('project','fact','test');return run['id']
    finally:e.close()

def test_backup_restore_roundtrip(tmp_path):
    root=tmp_path/'original';rid=completed_workspace(root)
    backup(root,tmp_path/'backup');restore(tmp_path/'backup',tmp_path/'restored')
    restored=tmp_path/'restored'; e=Engine(restored)
    try:
        assert e.store.run(rid)['status']=='completed'
        assert (restored/'output/result.jsonl').read_text()=='{"x":1}\n'
        assert e.store.memory_list('project')[0]['value']=='test'
    finally:e.close()

def test_backup_tamper_and_no_overwrite(tmp_path):
    root=tmp_path/'original';completed_workspace(root);snap=tmp_path/'backup';backup(root,snap)
    with pytest.raises(PipelineError):restore(snap,root)
    (snap/'output/result.jsonl').write_text('modified')
    with pytest.raises(PipelineError):restore(snap,tmp_path/'restored')
    assert not (tmp_path/'restored').exists()

def test_backup_reject_symlink(tmp_path):
    root=tmp_path/'original';completed_workspace(root);(root/'input/link.txt').symlink_to(root/'output/result.jsonl')
    with pytest.raises(PipelineError):backup(root,tmp_path/'snapshot')
    assert not (tmp_path/'snapshot').exists()

def test_bounded_join(tmp_path):
    from agentic_pipeline import Pipeline
    e=Engine(tmp_path)
    try:
        p=Pipeline.parse({'id':'joined','nodes':[{'id':'left','kind':'input','config':{'format':'inline','records':[{'id':1},{'id':2}]}},{'id':'right','kind':'input','config':{'format':'inline','records':[{'key':1,'value':'A'},{'key':1,'value':'B'}]}},{'id':'joined','kind':'join','depends_on':['left','right'],'config':{'left_key':'id','right_key':'key','mode':'left'}},{'id':'export','kind':'output','depends_on':['joined'],'config':{'path':'output/joined.jsonl'}}]})
        r=asyncio.run(e.run(p));assert r['status']=='completed'
        import json
        rows=[json.loads(x) for x in (tmp_path/'output/joined.jsonl').read_text().splitlines()];assert len(rows)==3;assert rows[-1]=={'left':{'id':2},'right':None}
    finally:e.close()

def test_persistent_embedding_cache(tmp_path):
    from agentic_pipeline import Pipeline
    from agentic_pipeline.providers import Model
    from agentic_pipeline.retrieval import cached_embeddings
    from types import SimpleNamespace
    class C:
        def __init__(self,store):self.store=store;self.calls=0
        async def embed(self,provider,texts):self.calls+=1;return [[1,2] for _ in texts]
    e=Engine(tmp_path)
    try:
        ctx=C(e.store); provider=SimpleNamespace(model=Model('http://127.0.0.1:11434','embed',protocol='ollama',expected_digest='a'*64,embeddings=True))
        assert asyncio.run(cached_embeddings(ctx,provider,['doc'],True))==[[1,2]];assert ctx.calls==1
    finally:e.close()
    e=Engine(tmp_path)
    try:
        ctx=C(e.store);assert asyncio.run(cached_embeddings(ctx,provider,['doc'],True))==[[1,2]];assert ctx.calls==0
    finally:e.close()

def test_draft_revision_and_reopen(tmp_path):
    from agentic_pipeline.web_api import StudioService
    import json
    service=StudioService(tmp_path)
    draft=json.loads(json.dumps({'pipeline':plan({'format':'inline','text':'abc'},'Convert format','output/out.jsonl').snapshot(),'positions':{'input':[10,20]}}))
    first=service.request('POST','/draft',{'revision':None,'draft':draft})
    with pytest.raises(PipelineError):service.request('POST','/draft',{'revision':None,'draft':draft})
    service.managed.close()
    reopened=StudioService(tmp_path)
    try:
        loaded=reopened.request('GET','/draft',{});assert loaded['revision']==first['revision'];assert loaded['draft']['positions']=={'input':[10,20]}
        bad={**draft,'positions':{'unknown':[10,20]}}
        with pytest.raises(PipelineError):reopened.request('POST','/draft',{'revision':first['revision'],'draft':bad})
    finally:reopened.managed.close()

def test_empty_draft_and_preferences(tmp_path):
    from agentic_pipeline.web_api import StudioService
    s=StudioService(tmp_path)
    try:
        assert s.request('GET','/preferences',{})=={'theme':'Mocha','start_managed':True}
        s.request('POST','/preferences',{'theme':'Latte','start_managed':False})
        s.request('POST','/draft',{'revision':None,'draft':{'pipeline':{'id':'empty','nodes':[]},'positions':{}}})
        with pytest.raises(PipelineError):s.request('POST','/preferences',{'theme':'script','start_managed':False})
    finally:s.managed.close()
    s=StudioService(tmp_path)
    try:
        assert s.preferences()=={'theme':'Latte','start_managed':False}
        assert s.request('GET','/draft',{})['draft']['pipeline']['nodes']==[]
    finally:s.managed.close()

def test_user_journey_over_http(tmp_path):
    import base64, http.client, json, threading, time
    from agentic_pipeline.web_api import StudioServer
    def start():
        server=StudioServer(tmp_path);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();return server,thread
    def stop(server,thread):server.shutdown();server.server_close();thread.join(timeout=5)
    def call(server,path,data=None):
        c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
        try:
            headers={'Authorization':'Bearer '+server.token,'Origin':server.origin,'Content-Type':'application/json'}
            c.request('GET' if data is None else 'POST','/api/v1'+path,body=None if data is None else json.dumps(data),headers=headers)
            response=c.getresponse();payload=json.loads(response.read());assert response.status==200,payload;return payload
        finally:c.close()
    server,thread=start()
    try:
        assert call(server,'/health')['ready']
        source=call(server,'/import',{'name':'data.csv','content':base64.b64encode(b'name\n Ada \nAda\n').decode()})
        d=call(server,'/plan',{'source':source,'objective':'Clean and deduplicate','destination':'output/clean.jsonl','name':'demo'})
        assert call(server,'/validate',{'pipeline':d['pipeline']})['order']
        d['positions']['input']=[50,60]
        rev=call(server,'/draft',{'revision':None,'draft':d})['revision']
        call(server,'/workflows',{'name':'demo',**d});call(server,'/run',{'pipeline':d['pipeline']})
        deadline=time.monotonic()+5
        while call(server,'/status')['busy'] and time.monotonic()<deadline:time.sleep(.02)
        run=call(server,'/runs/'+call(server,'/status')['active']);assert run['status']=='completed'
        assert (tmp_path/'output/clean.jsonl').read_text()=='{"name":"Ada"}\n'
        call(server,'/automations',{'name':'daily','pipeline':d['pipeline'],'mode':'daily','at':'09:00'});call(server,'/automations/enable',{'name':'daily','enabled':True})
    finally:stop(server,thread)
    server,thread=start()
    try:
        assert call(server,'/draft')['revision']==rev
        assert call(server,'/draft')['draft']['positions']['input']==[50,60]
        assert call(server,'/workflows')==['demo']
        assert call(server,'/automations')[0]['enabled']==1
        assert call(server,'/runs')[0]['status']=='completed'
        assert call(server,'/artifacts')
    finally:stop(server,thread)
