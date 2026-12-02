import { btn, el, empty } from '../components/dom.js';
import { workspaceState } from '../core/state.js';
import { checkpoint } from './drafts.js';
import { message } from '../components/feedback.js';
import { api } from '../core/api.js';
import { connect, duplicateNode, removeNode } from './actions.js';
import type { Run } from '../core/types.js';
import { area, choice, field, pre } from '../components/forms.js';
import { show } from '../core/navigation.js';
export function createInspector(host: HTMLElement) {
    const inspector = el('aside', '', 'inspector');
    inspector.id = 'node-inspector';
    host.append(inspector);
    function inspect() {
        inspector.replaceChildren(el('div', 'Node settings', 'sectionlabel'));
        const n = workspaceState.draft.pipeline.nodes.find(n => n.id === workspaceState.selected);
        if (!n) {
            empty(inspector, 'Select a node', 'Configure its settings, connect inputs or inspect its output. Double-click an edge to remove it.', 'settings');
            return;
        }
        inspector.append(el('h3', n.id));
        const advanced = el('details');
        advanced.append(el('summary', 'Advanced configuration'));
        const cfg = area(advanced, 'Configuration (JSON)', JSON.stringify(n.config, null, 2));
        cfg.style.minHeight = '150px';
        if (n.kind === 'input' && n.config.format === 'inline' && typeof n.config.text === 'string') {
            const text = area(inspector, 'Input text', n.config.text);
            text.onchange = () => { checkpoint(); n.config.text = text.value; cfg.value = JSON.stringify(n.config, null, 2); };
        }
        if (n.kind === 'output' || n.kind === 'input' && typeof n.config.path === 'string') {
            const f = field(inspector, 'Workspace path', String(n.config.path || ''));
            f.onchange = () => { checkpoint(); n.config.path = f.value; cfg.value = JSON.stringify(n.config, null, 2); };
        }
        if (n.kind === 'agent') {
            const m = choice(inspector, 'Model', [...(workspaceState.catalog.models.includes(String(n.config.model)) ? [] : [String(n.config.model)]), ...workspaceState.catalog.models], String(n.config.model));
            const objective = area(inspector, 'Objective', String(n.config.objective || ''));
            if (n.config.model === 'configure-model')
                inspector.append(el('small', 'Connect an instruction-following model in Connections first.'));
            const mem = field(inspector, 'Memory scope (optional)', String(n.config.memory_scope || ''));
            const q = field(inspector, 'Memory query (optional)', String(n.config.memory_query || ''));
            m.onchange = objective.onchange = mem.onchange = q.onchange = () => {
                checkpoint();
                n.config.model = m.value;
                n.config.objective = objective.value;
                if (mem.value) {
                    n.config.memory_scope = mem.value;
                    n.config.memory_query = q.value;
                    n.config.memory_ranked = !!q.value;
                }
                else {
                    delete n.config.memory_scope;
                    delete n.config.memory_query;
                    delete n.config.memory_ranked;
                }
                cfg.value = JSON.stringify(n.config, null, 2);
            };
        }
        if (n.kind === 'join') {
            const l = field(inspector, 'Left key', String(n.config.left_key || 'id'));
            const r = field(inspector, 'Right key', String(n.config.right_key || 'id'));
            const mode = choice(inspector, 'Join type', ['inner', 'left'], String(n.config.mode || 'inner'));
            l.onchange = r.onchange = mode.onchange = () => { checkpoint(); n.config.left_key = l.value; n.config.right_key = r.value; n.config.mode = mode.value; cfg.value = JSON.stringify(n.config, null, 2); };
            inspector.append(el('small', 'Connect left input first, then right. Matched rows contain left/right objects.'));
        }
        if (n.kind === 'hybrid_retrieve') {
            const em = choice(inspector, 'Embedding model', [String(n.config.model), ...(workspaceState.catalog.embedding_models || [])], String(n.config.model));
            const q = field(inspector, 'Search query', String(n.config.query || ''));
            em.onchange = q.onchange = () => { checkpoint(); n.config.model = em.value; n.config.query = q.value; cfg.value = JSON.stringify(n.config, null, 2); };
            const persist = choice(inspector, 'Reuse document embeddings', ['No', 'Yes'], n.config.persist_embeddings === true ? 'Yes' : 'No');
            persist.onchange = () => { checkpoint(); n.config.persist_embeddings = persist.value === 'Yes'; cfg.value = JSON.stringify(n.config, null, 2); };
            inspector.append(el('small', 'Search up to 256 bounded records. Persistent vectors require a digest-pinned native Ollama model.'));
        }
        advanced.append(btn('Apply JSON', () => {
            const raw = JSON.parse(cfg.value);
            if (!raw || typeof raw !== 'object' || Array.isArray(raw))
                throw Error('Configuration must be an object');
            checkpoint();
            n.config = raw;
            message('Node settings updated');
        }));
        inspector.append(advanced);
        const dep = choice(inspector, 'Connect from', ['', ...workspaceState.draft.pipeline.nodes.filter(x => x.id !== n.id && x.kind !== 'output').map(x => x.id)]);
        inspector.append(btn('Connect', () => {
            if (dep.value)
                connect(dep.value, n.id);
            inspect();
        }));
        for (const id of n.depends_on)
            inspector.append(btn('Disconnect ' + id, () => {
                checkpoint();
                n.depends_on = n.depends_on.filter(x => x !== id);
                if (n.when?.node === id)
                    n.when = null;
                workspaceState.graphRefresh();
                inspect();
            }));
        inspector.append(btn('Duplicate node', duplicateNode), btn('Delete node', removeNode, 'danger'));
        if (workspaceState.lastRun) {
            inspector.append(btn('Inspect run', () => show('Executions')), btn('Preview node output', async () => {
                const run = await api<Run>('/runs/' + workspaceState.lastRun);
                if (run.pipeline !== workspaceState.draft.pipeline.id)
                    throw Error('Latest run belongs to a different workflow');
                const record = run.nodes?.find(x => x.id === n.id);
                if (!record?.artifact)
                    throw Error('No completed output for this node');
                const digest = JSON.parse(record.artifact).digest;
                const value = await api<{
                    preview: string;
                    truncated: boolean;
                }>('/artifacts/' + digest);
                const result = el('details');
                result.open = true;
                result.append(el('summary', value.truncated ? 'Output preview (truncated)' : 'Output preview'));
                pre(result, value.preview);
                inspector.append(result);
            }));
        }
    }
    return inspect;
}
