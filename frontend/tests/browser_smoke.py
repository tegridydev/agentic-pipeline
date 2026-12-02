"""Optional Chromium acceptance test with offline or live loopback transport.

Default: the shipped ES modules execute in an isolated browser document with
synthetic workspace service calls. --live uses the real HTTP transport and CSP.
Requires developer-provided Playwright and Chromium. No downloads or real model.
"""
from pathlib import Path
import argparse
import base64
import json
import posixpath
import re
import sys
import tempfile
import threading
from contextlib import contextmanager, nullcontext
from urllib.parse import urlsplit, unquote

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from agentic_pipeline.web_api import StudioServer, StudioService


@contextmanager
def local_server(workspace):
    with StudioServer(workspace) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def offline_modules(page, service):
    # This fixture exercises ESM evaluation (including import resolution) without
    # navigating to a network origin or bypassing browser network policy.
    assets = ROOT / 'src/agentic_pipeline/web'
    html = (assets / 'index.html').read_text().replace('<link rel="icon" type="image/svg+xml" href="/favicon.svg">','').replace('<link rel="stylesheet" href="/style.css">', '<style>' + (assets / 'style.css').read_text() + '</style>').replace('<script type="module" src="/app.js"></script>', '')
    def fixture_request(path, method, body):
        assert path.startswith('/api/v1/'), path
        try:
            return {'ok': True, 'value': service.request(method, unquote(path[len('/api/v1'):]), json.loads(body) if body else {})}
        except Exception as exc:
            return {'ok': False, 'value': {'error': str(exc)}}
    imports = {}
    for path in sorted(assets.rglob('*.js')):
        name = path.relative_to(assets).as_posix()
        # The shipped modules only use static relative imports. Give them stable
        # test-only names via an import map instead of flattening module scopes.
        def resolve(match):
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), match[2]))
            assert (assets / target).is_file()
            return match[1] + 'studio:' + target + match[3]
        code = re.sub(r"((?m:^import[^\n]*\bfrom)\s+['\"])(\.{1,2}/[^'\"]+)(['\"])", resolve, path.read_text())
        imports['studio:' + name] = 'data:text/javascript;base64,' + base64.b64encode(code.encode()).decode('ascii')
    page.expose_function('fixtureRequest', fixture_request)
    page.set_content(html)
    page.add_script_tag(content="""Object.defineProperty(window,'sessionStorage',{value:{getItem:()=> 'offline-fixture',setItem:()=>{},removeItem:()=>{}}});
    window.fetch=async(path,options={})=>{const response=await fixtureRequest(path,options.method||'GET',options.body||null);return {ok:response.ok,json:async()=>response.value};};""")
    page.add_script_tag(type='importmap',content=json.dumps({'imports':imports}))
    page.add_script_tag(type='module',content="import 'studio:app.js';")


def run(executable, screenshots, live=False):
    from playwright.sync_api import sync_playwright
    if screenshots:
        screenshots.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as workspace, sync_playwright() as p:
        context = local_server(workspace) if live else nullcontext(None)
        with context as server:
            service = server.service if live else StudioService(workspace)
            exercise(p, executable, screenshots, service, server)


def exercise(p, executable, screenshots, service, server):
    from playwright.sync_api import expect
    live = server is not None
    browser = p.chromium.launch(executable_path=executable, headless=True)
    errors=[]
    blocked=[]
    try:
        page = browser.new_page(viewport={'width':1724,'height':896}, device_scale_factor=1)
        page.set_default_timeout(8000)
        page.on('pageerror',lambda e:errors.append(str(e)))
        def local_only(route):
            url = urlsplit(route.request.url)
            if live and f'{url.scheme}://{url.netloc}' == server.origin:
                route.continue_()
            elif url.scheme in ('data','blob','about'):
                route.continue_()
            else:
                blocked.append(route.request.url)
                route.abort()
        page.route('**/*', local_only)
        if live:
            response=page.goto(server.origin+'/#session='+server.token)
            assert response and response.ok
            assert "script-src 'self'" in response.headers['content-security-policy']
            assert page.request.get(server.origin+'/api/v1/nodes').status == 401
            assert page.request.get(server.origin+'/models.json').status == 404
        else:
            offline_modules(page, service)
        expect(page.get_by_role('heading',name='Overview',exact=True)).to_be_visible(timeout=10000)
        expect(page.get_by_text('No executions yet',exact=True)).to_be_visible()
        expect(page.locator('#connection')).to_have_text('Connected')
        if screenshots: page.screenshot(path=str(screenshots/'overview-mocha.png'))
        # All routes render with real service data. No model downloads are requested.
        routes={'Local AI':'Local AI setup','Settings':'Settings','Memory':'Memory','Data & artifacts':'Data & artifacts','Automations':'Automations','Executions':'Executions'}
        for label,heading in routes.items():
            page.get_by_role('navigation').get_by_role('button',name=label,exact=True).click()
            expect(page.get_by_role('heading',name=heading,exact=True,level=1)).to_be_visible()
            if label=='Local AI':
                expect(page.get_by_role('heading',name='Configured models')).to_be_visible()
                if screenshots: page.screenshot(path=str(screenshots/'local-ai-mocha.png'))
            if label=='Settings': expect(page.get_by_role('heading',name='Appearance')).to_be_visible()
            if label=='Automations': expect(page.get_by_role('heading',name='Recent attempts')).to_be_visible()
            if label=='Data & artifacts': expect(page.get_by_text('No artifacts yet',exact=True)).to_be_visible()
            if label=='Executions': expect(page.get_by_text('No executions yet',exact=True)).to_be_visible()
        print('PASS: overview and six resource/system views (studio tested next)',flush=True)
        # Actual browser file import, objective planning and graph creation.
        page.get_by_role('navigation').get_by_role('button',name='Overview').click()
        page.get_by_label('Import data file').set_input_files({'name':'sample.csv','mimeType':'text/csv','buffer':b'name\nAda\nAda\n'})
        expect(page.get_by_label('Source',exact=True)).to_have_value('Workspace file')
        page.get_by_role('button',name='Build workflow',exact=True).click()
        expect(page.locator('.node')).not_to_have_count(0)
        # Deterministic workflow: build, inspect, validate, persist, run.
        page.get_by_role('navigation').get_by_role('button',name='Overview').click()
        page.get_by_role('button',name='Try sample workflow').click()
        expect(page.locator('.node')).not_to_have_count(0)
        expect(page.locator('.toolbar button',has_text='Run')).to_be_visible()
        page.get_by_role('button',name='Validate',exact=True).click()
        expect(page.locator('#message')).to_have_text('Workflow is valid')
        page.get_by_role('button',name='Save workflow',exact=True).click()
        expect(page.locator('#message')).to_have_text('Workflow saved')
        page.locator('.node').first.click()
        expect(page.get_by_role('button',name='Duplicate node')).to_be_visible()
        card=page.locator('.node').first
        before=card.evaluate('(node)=>[node.style.left,node.style.top]');bounds=card.bounding_box()
        page.mouse.move(bounds['x']+35,bounds['y']+12);page.mouse.down();page.mouse.move(bounds['x']+75,bounds['y']+32,steps=5);page.mouse.up()
        assert card.evaluate('(node)=>[node.style.left,node.style.top]')!=before
        page.get_by_role('button',name='Undo',exact=True).click()
        assert page.locator('.node').first.evaluate('(node)=>[node.style.left,node.style.top]')==before
        page.locator('.node').first.click()
        original_count=page.locator('.node').count();page.get_by_role('button',name='Duplicate node').click();expect(page.locator('.node')).to_have_count(original_count+1)
        page.get_by_role('button',name='Undo',exact=True).click();expect(page.locator('.node')).to_have_count(original_count)
        page.get_by_role('button',name='Nodes',exact=True).click();expect(page.locator('#node-library')).not_to_be_visible()
        page.get_by_role('button',name='Nodes',exact=True).click();expect(page.locator('#node-library')).to_be_visible()
        page.locator('.node').first.click()
        if screenshots: page.screenshot(path=str(screenshots/'studio-mocha.png'))
        page.get_by_role('button',name='Run',exact=True).click()
        expect(page.locator('#message')).to_contain_text('completed',timeout=15000)
        assert service.request('GET','/runs',{})[0]['status']=='completed'
        page.get_by_role('navigation').get_by_role('button',name='Executions').click()
        page.get_by_role('button',name='Inspect',exact=True).first.click()
        expect(page.get_by_role('button',name='Preview',exact=True).first).to_be_visible()
        page.get_by_role('button',name='Preview',exact=True).first.click()
        expect(page.locator('pre').last).to_be_visible()
        if screenshots: page.screenshot(path=str(screenshots/'executions-mocha.png'))
        page.get_by_role('navigation').get_by_role('button',name='Data & artifacts').click()
        page.get_by_role('button',name='Preview',exact=True).first.click()
        expect(page.locator('pre')).to_be_visible()
        if screenshots: page.screenshot(path=str(screenshots/'artifacts-mocha.png'))
        page.get_by_role('navigation').get_by_role('button',name='Automations',exact=True).click()
        page.get_by_role('button',name='Create disabled automation').click()
        expect(page.get_by_role('button',name='Enable',exact=True)).to_be_visible()
        page.get_by_role('button',name='Enable',exact=True).click();expect(page.get_by_role('button',name='Disable',exact=True)).to_be_visible()
        assert service.request('GET','/automations',{})[0]['enabled']==1
        page.get_by_role('button',name='Disable',exact=True).click();expect(page.get_by_role('button',name='Enable',exact=True)).to_be_visible()
        if screenshots: page.screenshot(path=str(screenshots/'automations-mocha.png'))
        page.get_by_role('navigation').get_by_role('button',name='Memory',exact=True).click()
        page.get_by_label('Key',exact=True).fill('fixture-fact');page.get_by_role('button',name='Save entry',exact=True).click();expect(page.locator('pre')).to_contain_text('Example fact')
        if screenshots: page.screenshot(path=str(screenshots/'memory-mocha.png'))
        print('PASS: file import, sample workflow validation, drag, duplicate, undo, save, execution, previews, automation and memory',flush=True)
        # Persist each palette and verify overview rendering and responsive dimensions.
        for theme,cls in [('Latte','light'),('Macchiato','macchiato'),('Frappé','frappe'),('Mocha','')]:
            page.get_by_role('navigation').get_by_role('button',name='Settings').click()
            if theme=='Latte':
                page.get_by_role('button',name='Latte Light').click();expect(page.get_by_label('Theme',exact=True)).to_have_value('Latte')
            else: page.get_by_label('Theme',exact=True).select_option(theme)
            page.get_by_role('button',name='Save preferences').click()
            expect(page.locator('#message')).to_have_text('Preferences saved in workspace')
            assert service.preferences()['theme']==theme
            assert page.locator('html').get_attribute('class')==cls
            page.get_by_role('navigation').get_by_role('button',name='Overview').click()
            expect(page.locator('.overview-metrics')).to_be_visible()
            expect(page.get_by_role('heading',name='Recent executions')).to_be_visible()
            if screenshots and theme in ('Latte','Mocha'): page.screenshot(path=str(screenshots/f'overview-{theme.lower()}-populated.png'))
            if screenshots and theme=='Latte': page.screenshot(path=str(screenshots/'overview-latte.png'))
        print('PASS: all four persisted palettes',flush=True)
        page.set_viewport_size({'width':1024,'height':768})
        expect(page.locator('#nav-toggle')).to_have_attribute('aria-expanded','false')
        page.locator('#nav-toggle').click()
        expect(page.locator('#nav-toggle')).to_have_attribute('aria-expanded','true')
        page.set_viewport_size({'width':390,'height':844})
        expect(page.locator('#nav-toggle')).to_have_attribute('aria-expanded','false')
        page.locator('#nav-toggle').click();expect(page.locator('#sidebar')).to_be_visible()
        page.keyboard.press('Escape');expect(page.locator('#nav-toggle')).to_have_attribute('aria-expanded','false');expect(page.locator('#sidebar')).not_to_be_visible()
        assert page.evaluate('document.querySelector(".page").scrollWidth <= document.querySelector(".page").clientWidth + 1')
        if screenshots: page.screenshot(path=str(screenshots/'overview-mobile.png'))
        page.locator('#nav-toggle').click();page.get_by_role('navigation').get_by_role('button',name='Workflow studio').click()
        expect(page.locator('.canvas')).to_be_visible();expect(page.locator('#nav-toggle')).to_have_attribute('aria-expanded','false');expect(page.locator('#sidebar')).not_to_be_visible()
        assert page.evaluate('document.querySelector(".studio").scrollWidth <= document.querySelector(".studio").clientWidth + 1')
        if screenshots: page.screenshot(path=str(screenshots/'studio-mobile.png'))
        assert not errors, errors
        assert not blocked, blocked
        assert '#session=' not in page.url
        print('PASS: rendered eight views, sample validation/save/run/preview, all four themes, desktop/tablet/mobile navigation and overflow; no page errors')
    finally:
        browser.close()
        if not live:
            service.worker_stop.set()
            service.managed.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--chromium',required=True,help='Path to an already installed Chromium executable')
    parser.add_argument('--screenshots',type=Path)
    parser.add_argument('--live',action='store_true',help='Exercise the actual local HTTP transport and browser CSP')
    args=parser.parse_args();run(args.chromium,args.screenshots,args.live)
