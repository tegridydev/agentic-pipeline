import { workspaceState } from './core/state.js';
import { api, hasSession, setSession, clearSession, InvalidSession } from './core/api.js';
import { Catalog, Draft, Health } from './core/types.js';
import { applyTheme } from './core/theme.js';
import { report } from './components/feedback.js';
import { draftBadge } from './studio/drafts.js';
import { initialiseNavigation, show } from './core/router.js';
import { $, btn, el, empty } from './components/dom.js';
import { pollLoop } from './core/polling.js';
import { bindNavigation } from './core/navigation.js';
import { studio } from './studio/editor.js';
bindNavigation(show, studio);
initialiseNavigation();
applyTheme('Mocha');
async function start() {
    [workspaceState.catalog, workspaceState.healthReport] = await Promise.all([
        api<Catalog>('/nodes'), api<Health>('/health'),
    ]);
    try {
        workspaceState.preferences = await api('/preferences');
        applyTheme(workspaceState.preferences.theme);
    }
    catch (error) {
        report(error);
    }
    try {
        const saved = await api<{
            revision: string | null;
            draft: Draft | null;
        }>('/draft');
        workspaceState.revision = saved.revision;
        if (saved.draft)
            workspaceState.draft = saved.draft;
    }
    catch (error) {
        report(error);
    }
    draftBadge();
    show('Home');
    void pollLoop();
}
function showSignIn(message = 'Copy the session key from the terminal that launched Studio. The key stays in this browser session.') {
    $('connection').textContent = 'Sign-in required';
    $('connection').className = 'status-chip pending';
    const view = el('div', '', 'page');
    empty(view, 'Connect to local Studio', message, 'shield');
    const form = el('form') as HTMLFormElement;
    const label = el('label', 'Session key');
    const input = document.createElement('input');
    input.type = 'password'; input.autocomplete = 'off'; input.required = true;
    input.maxLength = 256; input.id = 'studio-session-key'; label.htmlFor = input.id;
    const submit = document.createElement('button');
    submit.type = 'submit'; submit.textContent = 'Connect'; submit.className = 'primary';
    form.append(label, input, submit);
    form.addEventListener('submit', event => {
        event.preventDefault();
        setSession(input.value.trim());
        input.value = '';
        submit.disabled = true;
        void connect();
    });
    view.append(form);
    $('main').replaceChildren(view);
    input.focus();
}
async function connect(): Promise<void> {
    if (!hasSession()) { showSignIn(); return; }
    try { await start(); }
    catch (error) {
        if (error instanceof InvalidSession) {
            clearSession();
            showSignIn(error.message);
            return;
        }
        report(error);
        $('connection').textContent = 'Disconnected';
        $('connection').className = 'status-chip error';
        const failed = el('div', '', 'page');
        empty(failed, 'Workspace connection failed', error instanceof Error ? error.message : String(error), 'shield');
        failed.append(btn('Retry connection', () => void connect(), 'primary'));
        failed.append(btn('Enter session key', () => { clearSession(); showSignIn(); }));
        $('main').replaceChildren(failed);
    }
}
void connect();
