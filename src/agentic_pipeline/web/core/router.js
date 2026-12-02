import { home } from '../views/overview.js';
import { studio } from '../studio/editor.js';
import { automations } from '../views/automations.js';
import { executions } from '../views/executions.js';
import { artifacts } from '../views/artifacts.js';
import { connections } from '../views/connections.js';
import { memory } from '../views/memory.js';
import { settingsPage } from '../views/settings.js';
import { $, btn, el, empty, icon } from '../components/dom.js';
import { workspaceState } from './state.js';
import { report } from '../components/feedback.js';
import { duplicateNode, removeNode } from '../studio/actions.js';
import { redo, undo } from '../studio/drafts.js';
export const routes = { Home: home, Studio: studio, Automations: automations, Executions: executions, Data: artifacts, Connections: connections, Memory: memory, Settings: settingsPage };
export const navItems = [{ group: 'Workspace', items: [['Home', 'Overview', 'home'], ['Studio', 'Workflow studio', 'workflow'], ['Automations', 'Automations', 'clock'], ['Executions', 'Executions', 'activity']] }, { group: 'Resources', items: [['Data', 'Data & artifacts', 'data'], ['Connections', 'Local AI', 'cpu'], ['Memory', 'Memory', 'memory']] }, { group: 'System', items: [['Settings', 'Settings', 'settings']] }];
export const navButtons = new Map();
export const narrow = window.matchMedia('(max-width:760px)'), tablet = window.matchMedia('(max-width:1100px)');
export function navExpanded() { return narrow.matches ? document.body.classList.contains('nav-open') : tablet.matches ? document.body.classList.contains('nav-expanded') : !document.body.classList.contains('nav-collapsed'); }
export function syncNav() { const expanded = navExpanded(); $('nav-toggle').setAttribute('aria-expanded', String(expanded)); $('nav-toggle').setAttribute('aria-label', expanded ? 'Collapse navigation' : 'Expand navigation'); $('nav-scrim').hidden = !narrow.matches || !expanded; $('sidebar').inert = narrow.matches && !expanded; }
export function closeNav(restoreFocus = false) {
    document.body.classList.remove('nav-open');
    syncNav();
    if (restoreFocus)
        $('nav-toggle').focus();
}
export function toggleNav() {
    if (narrow.matches)
        document.body.classList.toggle('nav-open');
    else if (tablet.matches)
        document.body.classList.toggle('nav-expanded');
    else
        document.body.classList.toggle('nav-collapsed');
    syncNav();
    if (narrow.matches && navExpanded())
        navButtons.get(workspaceState.page)?.focus();
}
export function show(name) {
    if (!Object.hasOwn(routes, name))
        return;
    if (name === 'Studio' && workspaceState.page !== 'Studio')
        workspaceState.fitOnOpen = true;
    workspaceState.page = name;
    for (const [key, b] of navButtons) {
        b.classList.toggle('active', key === name);
        if (key === name)
            b.setAttribute('aria-current', 'page');
        else
            b.removeAttribute('aria-current');
    }
    $('page-title').textContent = navButtons.get(name)?.title || name;
    $('summary').textContent = '';
    closeNav();
    $('main').replaceChildren(el('div', 'Loading workspace…', 'loading-view'));
    Promise.resolve().then(() => {
        if (workspaceState.page === name)
            return routes[name]();
    }).catch(e => {
        report(e);
        if (workspaceState.page === name && $('main').querySelector('.loading-view')) {
            const failed = el('div', '', 'page');
            empty(failed, 'Unable to load this view', e instanceof Error ? e.message : String(e), 'shield');
            failed.append(btn('Retry', () => show(name), 'primary'));
            $('main').replaceChildren(failed);
        }
    });
}
export function initialiseNavigation() {
    $('brand-mark').append(icon('workflow'));
    $('workspace-mark').append(icon('shield'));
    $('nav-toggle').append(icon('menu'));
    $('nav-toggle').onclick = toggleNav;
    $('nav-scrim').onclick = () => closeNav(true);
    for (const query of [narrow, tablet])
        query.addEventListener('change', () => { document.body.classList.remove('nav-open', 'nav-expanded', 'nav-collapsed'); syncNav(); });
    for (const section of navItems) {
        $('nav').append(el('div', section.group, 'nav-heading'));
        for (const [name, label, symbol] of section.items) {
            const b = btn('', () => {
                show(name);
                if (narrow.matches)
                    $('main').focus();
            });
            b.append(icon(symbol), el('span', label, 'nav-label'));
            b.title = label;
            b.setAttribute('aria-label', label);
            navButtons.set(name, b);
            $('nav').append(b);
        }
    }
    syncNav();
    document.querySelector('.skip-link')?.addEventListener('click', e => { e.preventDefault(); $('main').focus(); });
    document.addEventListener('keydown', e => {
        if (e.key === 'Escape' && narrow.matches && navExpanded()) {
            closeNav(true);
            return;
        }
        if (workspaceState.page !== 'Studio' || e.target.matches('input,textarea,select'))
            return;
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'd') {
            e.preventDefault();
            duplicateNode();
            return;
        }
        if (e.key === 'Delete') {
            removeNode();
            e.preventDefault();
        }
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
            e.preventDefault();
            e.shiftKey ? redo() : undo();
        }
    });
}
