import { panel, pre, screen } from '../components/forms.js';
import { api } from '../core/api.js';
import { Run } from '../core/types.js';
import { btn, el, empty, pill } from '../components/dom.js';
import { message } from '../components/feedback.js';
import { layout, setDraft } from '../studio/actions.js';
import { refreshEditor } from '../core/navigation.js';
export async function executions() {
    const p = screen('Executions', 'Inspect results, resume eligible runs and review artifacts.');
    const runs = await api<Run[]>('/runs');
    const list = panel(p, 'Run history', 'clock');
    const details = panel(p, 'Run details', 'activity');
    empty(details, 'Select an execution', 'Inspect a run to see its nodes, artifacts and recovery options.', 'activity');
    for (const r of runs) {
        const row = el('div', '', 'listrow');
        row.append(el('span', r.pipeline, 'grow'), pill(r.status), btn('Inspect', async () => {
            const run = await api<Run>('/runs/' + r.id);
            details.replaceChildren(el('h2', run.pipeline + ' · ' + run.status));
            for (const n of run.nodes || []) {
                const rr = el('div', '', 'listrow');
                rr.append(el('span', n.id, 'grow'), pill(n.status));
                if (n.artifact) {
                    const a = JSON.parse(n.artifact);
                    rr.append(btn('Preview', async () => {
                        const v = await api<{
                            preview: string;
                        }>('/artifacts/' + a.digest);
                        pre(details, v.preview);
                    }));
                }
                details.append(rr);
            }
            if (['paused', 'failed', 'cancelled', 'awaiting_approval', 'completed_with_errors'].includes(run.status))
                details.append(btn('Resume', async () => {
                    const approve = run.status === 'awaiting_approval' && confirm('Approve all approval checkpoints in this run?');
                    if (run.status === 'awaiting_approval' && !approve)
                        return;
                    const external = run.snapshot?.local_only === false;
                    if (external && !confirm('This workflow permits external data transmission. Continue?'))
                        return;
                    await api('/resume', { id: run.id, approve, allow_external: external });
                    message('Resume requested');
                }));
            if (run.snapshot)
                details.append(btn('Open workflow', () => { setDraft({ pipeline: run.snapshot!, positions: {} }); layout(); refreshEditor(); }));
        }));
        list.append(row);
    }
    if (!runs.length)
        empty(list, 'No executions yet', 'Run a workflow to populate your execution history.', 'activity');
}
