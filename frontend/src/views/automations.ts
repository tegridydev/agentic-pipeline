import { choice, field, panel, pre, screen } from '../components/forms.js';
import { btn, el, empty, pill } from '../components/dom.js';
import { workspaceState } from '../core/state.js';
import { api } from '../core/api.js';
import { message } from '../components/feedback.js';
export interface Automation {
    id: string;
    trigger: string;
    enabled: number;
    last_status: string;
}
export async function automations() {
    const p = screen('Automations', 'Run workflows on a schedule or file event. Keep the local worker active.');
    const a = panel(p, 'Worker', 'activity');
    const workerPill = pill(workspaceState.status.worker ? 'running' : 'stopped');
    workerPill.id = 'worker-status';
    a.append(workerPill, btn('Start worker', async () => { await api('/worker', { enabled: true }); message('Worker start requested'); }), btn('Stop worker', async () => { await api('/worker', { enabled: false }); message('Worker stop requested'); }));
    const b = panel(p, 'Create trigger for current workflow', 'clock');
    const name = field(b, 'Automation name', 'scheduled');
    const mode = choice(b, 'Trigger', ['interval', 'daily', 'weekly', 'folder', 'modified']);
    const at = field(b, 'Time (UTC)', '09:00', 'time');
    const days = el('fieldset');
    days.append(el('legend', 'Weekdays (UTC)'));
    const weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((name, i) => { const label = el('label', name); const c = el('input'); c.type = 'checkbox'; c.checked = i < 5; label.prepend(c); days.append(label); return c; });
    b.append(days);
    const minutes = field(b, 'Every N minutes', '15', 'number');
    const folder = field(b, 'Watch folder', 'input');
    const pattern = field(b, 'Filename pattern', '*.csv');
    const input = choice(b, 'Input node', workspaceState.draft.pipeline.nodes.filter(n => n.kind === 'input').map(n => n.id));
    const triggerFields = () => { minutes.closest('.field')?.classList.toggle('hidden', mode.value !== 'interval'); at.closest('.field')?.classList.toggle('hidden', !['daily', 'weekly'].includes(mode.value)); days.classList.toggle('hidden', mode.value !== 'weekly'); for (const f of [folder, pattern, input])
        f.closest('.field')?.classList.toggle('hidden', !['folder', 'modified'].includes(mode.value)); };
    mode.onchange = triggerFields;
    triggerFields();
    b.append(btn('Create disabled automation', async () => { await api('/automations', { name: name.value, pipeline: workspaceState.draft.pipeline, mode: mode.value, minutes: Number(minutes.value), folder: folder.value, pattern: pattern.value, input_id: input.value, at: at.value, days: weekdays.flatMap((v, i) => v.checked ? [i] : []) }); message('Automation created; enable it when ready'); await automations(); }, 'primary'));
    const c = panel(p, 'Configured automations', 'workflow');
    const configured = await api<Automation[]>('/automations');
    if (!configured.length)
        empty(c, 'No automations yet', 'Create a trigger from your current workflow, then enable it.', 'clock');
    for (const r of configured) {
        const row = el('div', '', 'listrow');
        const trigger = JSON.parse(r.trigger);
        const desc = trigger.mode === 'interval' ? 'Every ' + trigger.seconds / 60 + ' min' : trigger.mode === 'daily' || trigger.mode === 'weekly' ? trigger.mode + ' · ' + trigger.at + ' UTC' : trigger.mode + ' · ' + trigger.folder + '/' + trigger.pattern;
        row.append(el('span', r.id + ' · ' + desc + ' · ' + r.last_status, 'grow'), pill(r.enabled ? 'Enabled' : 'Disabled'), btn(r.enabled ? 'Disable' : 'Enable', async () => { await api('/automations/enable', { name: r.id, enabled: !r.enabled }); await automations(); }), btn('Delete', async () => {
            if (confirm('Delete automation ' + r.id + '?')) {
                await api('/automations/delete', { name: r.id });
                await automations();
            }
        }));
        c.append(row);
    }
    const d = panel(p, 'Recent attempts', 'activity');
    const attempts = await api<unknown[]>('/automations/attempts');
    if (attempts.length)
        pre(d, attempts);
    else
        empty(d, 'No attempts yet', 'Activity appears here when the worker runs a scheduled workflow.', 'clock');
}
