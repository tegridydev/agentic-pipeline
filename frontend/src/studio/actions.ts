import { workspaceState } from '../core/state.js';
import { Config, Draft, NodeDef } from '../core/types.js';
import { checkpoint, own } from './drafts.js';
import { show } from '../core/navigation.js';
import { canConnect } from '../graph.js';
import { refreshEditor } from '../core/navigation.js';
export function layout() {
    const depths = new Map<string, number>();
    const byId = new Map(workspaceState.draft.pipeline.nodes.map(n => [n.id, n]));
    const counts = new Map<number, number>();
    function depth(n: NodeDef, trail = new Set<string>()): number {
        if (depths.has(n.id))
            return depths.get(n.id)!;
        if (trail.has(n.id))
            return 0;
        const d = Math.max(0, ...n.depends_on.map(id => { const dep = byId.get(id); return dep ? 1 + depth(dep, new Set([...trail, n.id])) : 0; }));
        depths.set(n.id, d);
        return d;
    }
    for (const n of workspaceState.draft.pipeline.nodes) {
        const d = depth(n);
        const i = counts.get(d) || 0;
        counts.set(d, i + 1);
        workspaceState.draft.positions[n.id] = [35 + d * 240, 35 + i * 144];
    }
}
export function setDraft(d: Draft) { checkpoint(); workspaceState.draft = d; workspaceState.states = {}; workspaceState.selected = ''; workspaceState.lastRun = null; workspaceState.view = { x: 10, y: 20, z: 1 }; show('Studio'); }
export function connect(src: string, dst: string) {
    if (!canConnect(workspaceState.draft.pipeline.nodes, src, dst))
        throw Error('Invalid connection or cycle');
    const b = workspaceState.draft.pipeline.nodes.find(n => n.id === dst)!;
    if (b.depends_on.includes(src))
        return;
    checkpoint();
    b.depends_on.push(src);
    workspaceState.graphRefresh();
}
export function duplicateNode() {
    const n = workspaceState.draft.pipeline.nodes.find(n => n.id === workspaceState.selected);
    if (!n)
        return;
    if (workspaceState.draft.pipeline.nodes.length >= 256)
        throw Error('Workflow node limit reached');
    checkpoint();
    let i = 1;
    while (workspaceState.draft.pipeline.nodes.some(x => x.id === n.kind + '-copy-' + i))
        i++;
    const copy = structuredClone(n);
    copy.id = n.kind + '-copy-' + i;
    if (copy.kind === 'output' && typeof copy.config.path === 'string') {
        const original = copy.config.path;
        const dot = original.lastIndexOf('.');
        copy.config.path = dot > original.lastIndexOf('/') ? original.slice(0, dot) + '-' + copy.id + original.slice(dot) : original + '-' + copy.id;
    }
    const pos = own(workspaceState.draft.positions, n.id) || [30, 30];
    workspaceState.draft.pipeline.nodes.push(copy);
    workspaceState.draft.positions[copy.id] = [pos[0] + 40, pos[1] + 132];
    workspaceState.selected = copy.id;
    refreshEditor();
}
export function removeNode() {
    if (!workspaceState.selected)
        return;
    checkpoint();
    workspaceState.draft.pipeline.nodes = workspaceState.draft.pipeline.nodes.filter(n => n.id !== workspaceState.selected);
    for (const n of workspaceState.draft.pipeline.nodes) {
        n.depends_on = n.depends_on.filter(x => x !== workspaceState.selected);
        if (n.when?.node === workspaceState.selected)
            n.when = null;
    }
    delete workspaceState.draft.positions[workspaceState.selected];
    workspaceState.selected = '';
    refreshEditor();
}
export function kindIcon(k: string) { return k === 'input' ? 'input' : k === 'output' ? 'output' : k === 'agent' ? 'spark' : k === 'approval' || k === 'validate' ? 'shield' : k === 'hybrid_retrieve' ? 'memory' : 'layers'; }
export function kindColor(k: string) { return k === 'input' ? 'var(--blue)' : k === 'output' ? 'var(--teal)' : k === 'agent' ? 'var(--accent)' : k === 'approval' || k === 'validate' ? 'var(--yellow)' : 'var(--green)'; }
export function defaults(k: string): Config {
    switch (k) {
        case 'input': return { format: 'inline', records: [{ text: 'Example' }] };
        case 'output': return { path: 'output/result.jsonl' };
        case 'agent': return { model: workspaceState.catalog.models.find(x => x !== 'tiny-classifier') || 'configure-model', objective: 'Identify significant observations in the supplied record. Explain each finding using specific evidence, distinguish facts from hypotheses, and state material uncertainties. Do not invent data or claim external verification. Return a concise report in the text field.', schema: { type: 'object', properties: { text: { type: 'string' } }, required: ['text'] }, tools: [] };
        case 'hybrid_retrieve': return { model: workspaceState.catalog.embedding_models?.[0] || 'configure-embedding', query: 'Search your documents', limit: 5, max_items: 128, semantic_weight: .7 };
        case 'filter': return { field: 'text', equals: '' };
        case 'select': return { fields: ['text'] };
        case 'rename': return { mapping: { text: 'value' } };
        case 'bundle': return { max_items: 100 };
        case 'join': return { left_key: 'id', right_key: 'id', mode: 'inner', max_right_records: 10000 };
        case 'validate': return { schema: { type: 'object' } };
        default: return {};
    }
}
