import { workspaceState } from './state.js';
import { api } from './api.js';
import { $ } from '../components/dom.js';
import { updateOverview } from '../views/overview.js';
import { Run } from './types.js';
import { own } from '../studio/drafts.js';
import { message } from '../components/feedback.js';
export let polling = false;
export async function poll() {
    if (polling)
        return;
    polling = true;
    try {
        const wasBusy = workspaceState.status.busy;
        workspaceState.status = await api('/status');
        const workerBadge = document.getElementById('worker-status');
        if (workerBadge) {
            workerBadge.dataset.state = workspaceState.status.worker ? 'running' : 'stopped';
            workerBadge.textContent = workspaceState.status.worker ? 'running' : 'stopped';
        }
        $('connection').textContent = workspaceState.status.worker ? 'Worker active' : 'Connected';
        $('connection').className = 'status-chip good';
        updateOverview();
        if (workspaceState.status.active && (workspaceState.status.busy || wasBusy || workspaceState.status.active !== workspaceState.lastRun)) {
            const r = await api<Run>('/runs/' + workspaceState.status.active + '/status');
            workspaceState.lastRun = r.id;
            if (r.pipeline === workspaceState.draft.pipeline.id) {
                workspaceState.states = Object.fromEntries((r.nodes || []).map(n => [n.id, n.status]));
                if (workspaceState.page === 'Studio') {
                    for (const card of document.querySelectorAll<HTMLElement>('.node')) {
                        const s = card.querySelector('.state');
                        if (s instanceof HTMLElement) {
                            const value = own(workspaceState.states, card.dataset.node || '') || 'Ready';
                            s.textContent = value;
                            s.dataset.state = value.toLowerCase();
                        }
                    }
                }
            }
            message(r.status + ' · ' + r.pipeline);
        }
        if (workspaceState.status.error)
            message(workspaceState.status.error, true);
        if (workspaceState.status.worker_error)
            message('Automation worker: ' + workspaceState.status.worker_error, true);
    }
    catch (e) {
        $('connection').textContent = 'Disconnected';
        $('connection').className = 'status-chip error';
    }
    finally {
        polling = false;
    }
}
export async function pollLoop() { await poll(); window.setTimeout(() => void pollLoop(), document.hidden ? 15000 : workspaceState.status.busy ? 750 : workspaceState.status.worker ? 2500 : 5000); }
