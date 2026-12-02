"""Numbered menu and one-entry launcher tests using real workspace services.

No network downloads or real model inference are required by these tests.
"""
import copy
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from agentic_pipeline import terminal
from agentic_pipeline.cli import main
from agentic_pipeline.setup import initialise
from agentic_pipeline.storage import Store

ROOT = Path(__file__).resolve().parents[1]


def answers(monkeypatch, *values):
    supplied = iter(values)
    def ask(prompt=''):
        try:
            return next(supplied)
        except StopIteration:
            pytest.fail('Unexpected prompt: ' + prompt)
    monkeypatch.setattr('builtins.input', ask)


def test_single_entrypoint_and_version():
    assert not (ROOT/'pipeline.py').exists()
    result = subprocess.run([sys.executable, str(ROOT/'agentic.py'), '--version'], capture_output=True, text=True, check=True)
    from agentic_pipeline import __version__
    assert result.stdout.strip() == 'Agentic Pipeline '+__version__


def test_noninteractive_default_never_initialises(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.stdin,'isatty',lambda:False)
    assert main(['--root',str(tmp_path)]) == 2
    assert not list(tmp_path.iterdir())


def test_numbered_navigation_invalid_and_cancel(monkeypatch,capsys):
    answers(monkeypatch, '', 'x', '9999999999999999999999', '3', '2', '0')
    ui = terminal.Console()
    assert ui.choose('Options',[('One',1),('Two',2)]) == 2
    assert ui.choose('Options',[('One',1)]) is None
    assert capsys.readouterr().out.count('Enter a number') == 4


def test_no_terminal_control_injection(monkeypatch,capsys):
    monkeypatch.setenv('NO_COLOR','1')
    ui = terminal.Console()
    ui.line('test\x1b[2J\x07\n\u202eend')
    assert capsys.readouterr().out == 'test?[2J???end\n'
    assert not ui.colour


def test_runtime_offer_decline_default(monkeypatch,capsys):
    answers(monkeypatch,'')
    info = {'version':'3.14.10','platform':'Linux','architecture':'x86_64','url':'https://example.invalid/runtime','sha256':'a'*64,'location':'.agentic-runtime/fixture'}
    report = {'checks':[{'name':'CPython','current':'3.14.2','status':'upgrade_or_vendor_review_required'}]}
    assert not terminal.runtime_offer(terminal.Console(),report,info)
    assert 'a'*64 in capsys.readouterr().out


def test_preflight_no_network_then_initialise_and_menu(tmp_path,monkeypatch,capsys):
    from agentic_pipeline import preflight as checks
    monkeypatch.setattr(checks,'_json',lambda *args:pytest.fail('Unexpected network access'))
    monkeypatch.setattr(sys.stdin,'isatty',lambda:True)
    answers(monkeypatch,'n','0')
    assert main(['--root',str(tmp_path),'--allow-outdated-runtime']) == 0
    assert (tmp_path/'.pipeline/runs.sqlite').is_file()
    output = capsys.readouterr().out
    assert 'System and security checks' in output
    assert 'Live vulnerabilities have not been cleared' in output
    assert 'Main menu' in output


def good_report(tmp_path):
    from agentic_pipeline.preflight import preflight
    report = preflight(tmp_path)
    report['system']['ready'] = True
    report['system']['security_runtime']['meets_reviewed_floors'] = True
    return report


@pytest.mark.parametrize('problem',['system','runtime','manifest','source','advisory'])
def test_local_failures_block_workspace(tmp_path,monkeypatch,problem):
    from agentic_pipeline import preflight as checks
    report = good_report(tmp_path)
    if problem=='system': report['system']['ready']=False
    if problem=='runtime': report['system']['security_runtime']['meets_reviewed_floors']=False
    if problem=='manifest': report['manifests']['checks'][0]['passed']=False
    if problem=='source': report['source_heuristics']['findings']=[{'file':'test.py','line':1,'pattern':'fixture'}]
    if problem=='advisory': report['advisories']['findings']=[{'name':'fixture','version':'1','id':'TEST'}]
    monkeypatch.setattr(checks,'preflight',lambda *args,**kwargs:report)
    answers(monkeypatch)
    assert terminal.start(tmp_path) == 3
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('accept',[False,True])
def test_incomplete_online_requires_explicit_continuation(tmp_path,monkeypatch,accept,capsys):
    from agentic_pipeline import preflight as checks
    local = good_report(tmp_path)
    live = copy.deepcopy(local)
    live.update(online_requested=True,dependency_coverage_complete=False)
    live['advisories']={'status':'unavailable or incomplete','findings':[]}
    monkeypatch.setattr(checks,'preflight',lambda root,online=False: live if online else local)
    answers(monkeypatch,'y','y' if accept else 'n',*(['0'] if accept else []))
    assert terminal.start(tmp_path) == (0 if accept else 3)
    assert (tmp_path/'.pipeline').exists() is accept
    assert 'Advisory coverage: incomplete' in capsys.readouterr().out


def test_online_findings_cannot_be_approved_away(tmp_path,monkeypatch):
    from agentic_pipeline import preflight as checks
    local=good_report(tmp_path); live=copy.deepcopy(local)
    live.update(online_requested=True,dependency_coverage_complete=False)
    live['advisories']={'status':'unavailable or incomplete','findings':[{'name':'fixture','version':'1.0','id':'TEST'}]}
    monkeypatch.setattr(checks,'preflight',lambda root,online=False:live if online else local)
    answers(monkeypatch,'y')
    assert terminal.start(tmp_path)==3
    assert not list(tmp_path.iterdir())


def test_menu_import_save_run_preview_and_schedule(tmp_path,monkeypatch,capsys):
    """Exercise actual import, template, engine, journal, export and automation."""
    root=tmp_path/'workspace'; initialise(root)
    source=tmp_path/'sample.csv'; source.write_text('name,city\nAda,Brisbane\nAda,Brisbane\n',encoding='utf-8')
    ui=terminal.Console(); session=terminal.Session(root,ui,{},development=True)
    # Main > quick > clean > import > source > confirm > output > save and run > name
    # Main > results > artifact > first item. Main > automations > create > saved
    # workflow > daily > name > UTC time > enable. Main > exit.
    answers(monkeypatch,'2','1','2',str(source),'y','output/clean.jsonl','3','pipelines/clean.json',
            '6','2','2','5','2','1','2','daily-clean','08:00','y','0')
    try: assert session.run()==0
    finally: session.close()
    assert (root/'pipelines/clean.json').is_file()
    assert len(list((root/'input/imported').glob('*.csv')))==1
    data=[json.loads(line) for line in (root/'output/clean.jsonl').read_text().splitlines()]
    assert len(data)==1 and data[0]['name']=='Ada'
    store=Store(root,journal_only=True)
    try: assert store.run_rows(1)[0]['status']=='completed'
    finally: store.close()
    from agentic_pipeline.automation import Automations
    auto=Automations(root)
    try:
        rows=auto.list(); assert rows[0]['enabled']==1
        assert json.loads(rows[0]['trigger'])['at']=='08:00'
    finally: auto.close()
    output=capsys.readouterr().out
    assert 'Could not complete action' not in output
    assert 'Schedule saved' in output and 'Ada' in output


def test_menu_does_not_run_without_confirmation(tmp_path,monkeypatch):
    initialise(tmp_path)
    (tmp_path/'input/data.csv').write_text('a\n1\n')
    session=terminal.Session(tmp_path,terminal.Console(),{},development=True)
    answers(monkeypatch,'1','1','output/no.jsonl','0')
    session.quick()
    assert not (tmp_path/'output/no.jsonl').exists()


def test_remote_studio_uses_existing_private_server(tmp_path,monkeypatch):
    session=terminal.Session(tmp_path,terminal.Console(),{},development=True)
    session.command=Mock(return_value=0)
    answers(monkeypatch,'2','8765')
    session.studio()
    session.command.assert_called_once_with('gui','--no-browser','--port','8765')


def test_studio_back_keeps_running_terminal_manager(tmp_path,monkeypatch):
    session=terminal.Session(tmp_path,terminal.Console(),{})
    session.manager=Mock()
    manager=session.manager
    answers(monkeypatch,'0')
    session.studio()
    manager.close.assert_not_called()
    session.close()
    manager.close.assert_called_once()


def test_manager_download_requires_both_approvals(tmp_path,monkeypatch):
    from agentic_pipeline import local_ai
    session=terminal.Session(tmp_path,terminal.Console(),{})
    manager=Mock(); session.manager=manager
    manager.status.return_value={'phase':'Idle','installed':False,'running':False,'busy':False}
    monkeypatch.setattr(local_ai,'model_catalogue',lambda root:{'hardware':{'ram_bytes':16*1024**3,'workspace_free_bytes':80*1024**3},'models':[{'tag':'fixture:3b','fit':'candidate','download_gb_estimate':2}]})
    answers(monkeypatch,'1','1','n','1','1','y','n','0')
    manager.plan.return_value={'id':'fixture','model_digest':'a'*64}
    session.local_ai()
    manager.plan.assert_called_once_with('fixture:3b')
    manager.start.assert_not_called()


def test_managed_install_start_and_close(tmp_path,monkeypatch):
    from agentic_pipeline import local_ai
    session=terminal.Session(tmp_path,terminal.Console(),{})
    manager=Mock(); session.manager=manager
    manager.status.return_value={'phase':'Idle','installed':False,'running':False,'busy':False}
    monkeypatch.setattr(local_ai,'model_catalogue',lambda root:{'hardware':{'ram_bytes':16*1024**3,'workspace_free_bytes':80*1024**3},'models':[{'tag':'fixture:3b','fit':'candidate','download_gb_estimate':2}]})
    manager.plan.return_value={'id':'fixture'}
    session.wait_managed=Mock()
    answers(monkeypatch,'1','1','y','y','0')
    session.local_ai()
    manager.start.assert_called_once_with(plan_id='fixture',approved=True)
    session.close()
    manager.close.assert_called_once()


@pytest.mark.parametrize('passed,approve,expected',[(False,False,False),(True,False,False),(True,True,True)])
def test_capability_probe_is_synthetic_and_requires_approval(tmp_path,monkeypatch,passed,approve,expected):
    from agentic_pipeline import local_ai
    from agentic_pipeline.editing import save_model
    from agentic_pipeline.cli import models
    initialise(tmp_path)
    save_model(tmp_path,'local-primary',{'base_url':'http://127.0.0.1:1234/v1','model':'fixture'})
    async def probe(model,mode):
        assert model.structured and not model.external and mode=='json'
        return {'passed':passed}
    monkeypatch.setattr(local_ai,'capability_probe',probe)
    answers(monkeypatch,*(['y' if approve else 'n'] if passed else []))
    terminal.Session(tmp_path,terminal.Console(),{}).test_model('local-primary','json')
    assert models(tmp_path)['local-primary']['structured'] is expected


def test_recheck_findings_end_session(tmp_path,monkeypatch):
    from agentic_pipeline import preflight as checks
    report=good_report(tmp_path)
    report['source_heuristics']['findings']=[{'file':'fixture','line':1,'pattern':'fixture'}]
    monkeypatch.setattr(checks,'preflight',lambda *args,**kwargs:report)
    answers(monkeypatch,'7','1')
    session=terminal.Session(tmp_path,terminal.Console(),{})
    assert session.run()==3


def test_custom_objective_reviews_proposal_without_execution(tmp_path,monkeypatch,capsys):
    from agentic_pipeline import providers
    from agentic_pipeline.editing import save_model
    initialise(tmp_path)
    (tmp_path/'input/data.csv').write_text('name\nAda\n')
    save_model(tmp_path,'local-primary',{'base_url':'http://127.0.0.1:1234/v1','model':'fixture','structured':True})
    class Fixture:
        async def chat(self,messages,**kwargs):
            assert kwargs['tools']==[] and kwargs['schema']['type']=='object'
            assert 'Remove duplicates' in messages[-1]['content']
            return {'message':{'content':json.dumps({'steps':[{'kind':'deduplicate','parents':[0],'objective':''}]})}}
    monkeypatch.setattr(providers,'make_provider',lambda model:Fixture())
    from agentic_pipeline.templates import TEMPLATE_NAMES
    answers(monkeypatch,str(len(TEMPLATE_NAMES)+1),'1','1','output/custom.jsonl','Remove duplicates','y','2','pipelines/custom.json')
    terminal.Session(tmp_path,terminal.Console(),{}).quick()
    assert (tmp_path/'pipelines/custom.json').is_file()
    assert not (tmp_path/'output/custom.jsonl').exists()
    assert 'deduplicate' in capsys.readouterr().out


def test_runtime_preset_connects_only_after_consent(tmp_path,monkeypatch):
    from agentic_pipeline import local_ai
    from agentic_pipeline.cli import models
    initialise(tmp_path)
    async def discover(runtime,url,key):
        assert runtime=='llama.cpp' and url=='http://127.0.0.1:8080/v1' and key==''
        return {'models':['local-gguf']}
    monkeypatch.setattr(local_ai,'probe_runtime',discover)
    selection=str(list(local_ai.RUNTIMES).index('llama.cpp')+1)
    session=terminal.Session(tmp_path,terminal.Console(),{})
    answers(monkeypatch,selection,'','','n')
    session.connect_preset()
    assert not models(tmp_path)
    answers(monkeypatch,selection,'','','y','1','local-gguf','n')
    session.connect_preset()
    assert models(tmp_path)['local-gguf']['external'] is False
    assert models(tmp_path)['local-gguf']['model']=='local-gguf'


def test_saved_studio_workflow_is_usable_in_terminal(tmp_path,monkeypatch,capsys):
    from agentic_pipeline.templates import pipeline_template
    initialise(tmp_path)
    (tmp_path/'input/data.csv').write_text('a\n1\n1\n')
    p = pipeline_template('clean','input/data.csv','output/from-studio.jsonl')
    (tmp_path/'pipelines/visual.studio.json').write_text(json.dumps({'pipeline':p.snapshot(),'positions':{}}))
    answers(monkeypatch,'1','1','y')
    terminal.Session(tmp_path,terminal.Console(),{}).workflows()
    assert (tmp_path/'output/from-studio.jsonl').is_file()
    assert 'completed' in capsys.readouterr().out


def test_specialised_quick_workflow_runs_without_model(tmp_path,monkeypatch):
    from agentic_pipeline.templates import TEMPLATE_NAMES
    initialise(tmp_path)
    (tmp_path/'input/latency.jsonl').write_text('{"latency_ms":10}\n{"latency_ms":20}\n')
    choice=str(TEMPLATE_NAMES.index('latency-statistics')+1)
    answers(monkeypatch,choice,'1','output/latency.jsonl','1')
    terminal.Session(tmp_path,terminal.Console(),{}).quick()
    result=json.loads((tmp_path/'output/latency.jsonl').read_text())
    assert result['count']==2 and result['median']==15
