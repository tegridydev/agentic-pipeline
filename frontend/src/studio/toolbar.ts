import { btn, el, withIcon } from '../components/dom.js';
import { workspaceState } from '../core/state.js';
import { checkpoint, redo, saveDraft, undo } from './drafts.js';
import { message } from '../components/feedback.js';
import { api } from '../core/api.js';
import { layout } from './actions.js';
export function createToolbar(host: HTMLElement, fit: () => void) {
    const bar = el('div', '', 'toolbar');
    host.append(bar);
    const title = el('input');
    title.value = workspaceState.draft.pipeline.id;
    title.setAttribute('aria-label', 'Workflow name');
    title.style.width = '145px';
    title.onchange = () => { checkpoint(); workspaceState.draft.pipeline.id = title.value; };
    const keep = el('input');
    keep.type = 'checkbox';
    keep.checked = true;
    const keepLabel = el('label', 'Auto-rename outputs', 'keep-output');
    keepLabel.prepend(keep);
    keepLabel.title = 'If an output already exists, create a new filename without changing the saved workflow';
    bar.append(btn('Nodes', () => togglePanel('library')), btn('Settings', () => togglePanel('inspector')), title, btn('Save draft', async () => { await saveDraft(); message('Draft saved in your workspace'); }), btn('Save workflow', async () => { const names = await api<string[]>('/workflows'); if (names.includes(workspaceState.draft.pipeline.id) && !confirm('Replace saved workflow ' + workspaceState.draft.pipeline.id + '?'))
        return; await api('/workflows', { name: workspaceState.draft.pipeline.id, ...workspaceState.draft, replace: names.includes(workspaceState.draft.pipeline.id) }); await saveDraft(); message('Workflow saved'); }), btn('Export JSON', () => { const url = URL.createObjectURL(new Blob([JSON.stringify(workspaceState.draft.pipeline, null, 2)], { type: 'application/json' })); const a = el('a'); a.href = url; a.download = workspaceState.draft.pipeline.id + '.json'; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); }), btn('Validate', async () => { await api('/validate', { pipeline: workspaceState.draft.pipeline }); message('Workflow is valid'); }), btn('Layout', () => { checkpoint(); layout(); fit(); workspaceState.graphRefresh(); }), btn('Undo', undo), btn('Redo', redo), btn('Run', async () => { const external = workspaceState.draft.pipeline.local_only === false; if (external && !confirm('This workflow permits external data transmission. Continue?'))
        return; if (!workspaceState.draft.pipeline.nodes.length)
        throw Error('Create a workflow first'); await saveDraft(); const started = await api<{
        renamed?: Record<string, string>;
    }>('/run', { pipeline: workspaceState.draft.pipeline, allow_external: external, fresh_outputs: keep.checked }); workspaceState.states = {}; workspaceState.lastRun = null; workspaceState.graphRefresh(); message(Object.keys(started.renamed || {}).length ? 'Execution requested · using new output filenames' : 'Execution requested'); }, 'primary'), keepLabel, btn('Pause', async () => {
        if (!workspaceState.status.active)
            throw Error('No run selected');
        await api('/control', { id: workspaceState.status.active, action: 'pause' });
    }), btn('Cancel', async () => {
        if (!workspaceState.status.active)
            throw Error('No run selected');
        await api('/control', { id: workspaceState.status.active, action: 'cancel' });
    }));
    // Group related commands without replacing any existing event handler.
    const controls = [...bar.children];
    function togglePanel(which: 'library' | 'inspector') { const collapsed = host.classList.toggle('hide-' + which); const control = controls[which === 'library' ? 0 : 1]; control?.setAttribute('aria-expanded', String(!collapsed)); }
    controls[0]?.setAttribute('aria-expanded', 'true');
    controls[1]?.setAttribute('aria-expanded', 'true');
    controls[0]?.setAttribute('aria-controls', 'node-library');
    controls[1]?.setAttribute('aria-controls', 'node-inspector');
    const groups = [[0, 1, 2, 10], [3, 4, 5, 6], [7, 8, 9], [11, 12, 13]];
    const symbols: Record<number, string> = { 0: 'layers', 1: 'settings', 3: 'save', 4: 'save', 5: 'download', 6: 'check', 7: 'workflow', 8: 'undo', 9: 'redo', 10: 'play', 12: 'pause', 13: 'stop' };
    for (const indices of groups) {
        const group = el('div', '', 'toolbar-group');
        for (const i of indices) {
            const control = controls[i];
            if (control instanceof HTMLButtonElement && symbols[i])
                withIcon(control, symbols[i]);
            if (control)
                group.append(control);
        }
        bar.append(group);
    }
}
