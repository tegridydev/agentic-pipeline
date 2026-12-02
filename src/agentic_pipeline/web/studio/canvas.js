import { $, btn, el, icon } from '../components/dom.js';
import { workspaceState } from '../core/state.js';
import { changed, checkpoint, own } from './drafts.js';
import { report } from '../components/feedback.js';
import { connect, kindColor, kindIcon } from './actions.js';
import { edgeAdjacency } from '../graph.js';
export function createCanvas(host, inspect) {
    const canvas = el('div', '', 'canvas');
    host.append(canvas);
    const world = el('div', '', 'world');
    canvas.append(world);
    const canvasEmpty = el('div', '', 'canvas-empty');
    canvasEmpty.append(icon('workflow'), el('strong', 'Your workflow starts here'), el('span', 'Add a node from the library or build a workflow in Overview.'));
    canvas.append(canvasEmpty);
    const ns = 'http://www.w3.org/2000/svg';
    const edges = document.createElementNS(ns, 'svg');
    edges.classList.add('edges');
    world.append(edges);
    const nodes = el('div');
    world.append(nodes);
    const mini = document.createElementNS(ns, 'svg');
    mini.classList.add('minimap');
    canvas.append(mini);
    const zoom = el('div', '', 'zoom');
    canvas.append(zoom);
    const zoomLevel = el('span', '100%', 'zoom-level');
    zoom.append(btn('−', () => { workspaceState.view.z = Math.max(.25, workspaceState.view.z / 1.2); transform(); }), btn('+', () => { workspaceState.view.z = Math.min(2.5, workspaceState.view.z * 1.2); transform(); }), btn('Fit', () => { fit(); transform(); }), zoomLevel);
    function transform() { zoomLevel.textContent = Math.round(workspaceState.view.z * 100) + '%'; world.style.transform = `translate(${workspaceState.view.x}px,${workspaceState.view.y}px) scale(${workspaceState.view.z})`; canvas.style.backgroundPosition = `${workspaceState.view.x}px ${workspaceState.view.y}px`; canvas.style.backgroundSize = `${20 * workspaceState.view.z}px ${20 * workspaceState.view.z}px`; }
    function fit() {
        if (!workspaceState.draft.pipeline.nodes.length)
            return;
        const pts = Object.values(workspaceState.draft.positions);
        const minX = Math.min(...pts.map(p => p[0])), minY = Math.min(...pts.map(p => p[1])), maxX = Math.max(...pts.map(p => p[0])) + 190, maxY = Math.max(...pts.map(p => p[1])) + 104;
        workspaceState.view.z = Math.min(1.1, Math.max(.25, Math.min((canvas.clientWidth - 60) / (maxX - minX), (canvas.clientHeight - 70) / (maxY - minY))));
        workspaceState.view.x = 30 - minX * workspaceState.view.z;
        workspaceState.view.y = 30 - minY * workspaceState.view.z;
    }
    function path(a, b) { const dx = Math.max(45, Math.abs(b[0] - a[0]) * .5); return `M${a[0]} ${a[1]} C${a[0] + dx} ${a[1]} ${b[0] - dx} ${b[1]} ${b[0]} ${b[1]}`; }
    const edgeViews = new Map();
    let adjacent = edgeAdjacency(workspaceState.draft.pipeline.nodes);
    function redrawEdges() {
        adjacent = edgeAdjacency(workspaceState.draft.pipeline.nodes);
        const kindsById = new Map(workspaceState.draft.pipeline.nodes.map(n => [n.id, n.kind]));
        const live = new Set();
        for (const n of workspaceState.draft.pipeline.nodes) {
            const b = own(workspaceState.draft.positions, n.id);
            if (!b)
                continue;
            for (const id of n.depends_on) {
                const a = own(workspaceState.draft.positions, id);
                if (!a)
                    continue;
                const key = id + '→' + n.id;
                live.add(key);
                let edge = edgeViews.get(key);
                if (!edge) {
                    edge = document.createElementNS(ns, 'path');
                    edge.classList.add('edge');
                    edge.setAttribute('stroke', kindColor(kindsById.get(id) || ''));
                    edge.addEventListener('dblclick', ev => {
                        ev.stopPropagation();
                        checkpoint();
                        n.depends_on = n.depends_on.filter(x => x !== id);
                        if (n.when?.node === id)
                            n.when = null;
                        workspaceState.graphRefresh();
                        inspect();
                    });
                    edges.append(edge);
                    edgeViews.set(key, edge);
                }
                edge.setAttribute('d', path([a[0] + 190, a[1] + 52], [b[0], b[1] + 52]));
            }
        }
        for (const [key, edge] of edgeViews)
            if (!live.has(key)) {
                edge.remove();
                edgeViews.delete(key);
            }
    }
    function updateIncident(id) {
        for (const [source, target] of adjacent.get(id) ?? []) {
            const a = own(workspaceState.draft.positions, source), b = own(workspaceState.draft.positions, target);
            if (a && b)
                edgeViews.get(source + '→' + target)?.setAttribute('d', path([a[0] + 190, a[1] + 52], [b[0], b[1] + 52]));
        }
    }
    let pendingFrame = 0;
    const pendingNodes = new Set();
    function scheduleEdges(id) {
        pendingNodes.add(id);
        if (!pendingFrame)
            pendingFrame = requestAnimationFrame(() => {
                pendingFrame = 0;
                for (const n of pendingNodes)
                    updateIncident(n);
                pendingNodes.clear();
            });
    }
    function miniDraw() {
        mini.replaceChildren();
        const pts = Object.values(workspaceState.draft.positions);
        if (!pts.length)
            return;
        const minX = Math.min(...pts.map(p => p[0])), minY = Math.min(...pts.map(p => p[1])), w = Math.max(...pts.map(p => p[0])) - minX + 190, h = Math.max(...pts.map(p => p[1])) - minY + 104;
        mini.setAttribute('viewBox', `${minX - 20} ${minY - 20} ${w + 40} ${h + 40}`);
        for (const n of workspaceState.draft.pipeline.nodes) {
            const p = own(workspaceState.draft.positions, n.id);
            if (!p)
                continue;
            const r = document.createElementNS(ns, 'rect');
            r.setAttribute('x', String(p[0]));
            r.setAttribute('y', String(p[1]));
            r.setAttribute('width', '190');
            r.setAttribute('height', '104');
            r.setAttribute('rx', '12');
            r.setAttribute('fill', kindColor(n.kind));
            mini.append(r);
        }
    }
    function local(e) { const r = canvas.getBoundingClientRect(); return [(e.clientX - r.left - workspaceState.view.x) / workspaceState.view.z, (e.clientY - r.top - workspaceState.view.y) / workspaceState.view.z]; }
    function dragPort(e, id) {
        e.stopPropagation();
        e.preventDefault();
        const target = e.currentTarget;
        target.setPointerCapture(e.pointerId);
        const p = workspaceState.draft.positions[id];
        const line = document.createElementNS(ns, 'path');
        line.setAttribute('stroke', 'var(--accent)');
        line.setAttribute('fill', 'none');
        line.setAttribute('stroke-width', '2');
        edges.append(line);
        const move = (ev) => line.setAttribute('d', path([p[0] + 190, p[1] + 52], local(ev)));
        const end = (ev) => {
            target.removeEventListener('pointermove', move);
            target.removeEventListener('pointerup', end);
            target.removeEventListener('pointercancel', cancel);
            line.remove();
            const t = document.elementFromPoint(ev.clientX, ev.clientY)?.closest('.port.in');
            if (t?.dataset.node)
                try {
                    connect(id, t.dataset.node);
                    inspect();
                }
                catch (err) {
                    report(err);
                }
        };
        const cancel = () => { target.removeEventListener('pointermove', move); target.removeEventListener('pointerup', end); target.removeEventListener('pointercancel', cancel); line.remove(); };
        target.addEventListener('pointermove', move);
        target.addEventListener('pointerup', end);
        target.addEventListener('pointercancel', cancel);
        move(e);
    }
    function render() {
        canvasEmpty.hidden = workspaceState.draft.pipeline.nodes.length > 0;
        nodes.replaceChildren();
        for (const n of workspaceState.draft.pipeline.nodes) {
            const p = own(workspaceState.draft.positions, n.id) ?? (workspaceState.draft.positions[n.id] = [30, 30]);
            const card = el('article', '', 'node' + (workspaceState.selected === n.id ? ' selected' : ''));
            card.style.left = p[0] + 'px';
            card.style.top = p[1] + 'px';
            card.style.setProperty('--node-color', kindColor(n.kind));
            card.tabIndex = 0;
            card.dataset.node = n.id;
            const t = el('div', '', 'title');
            const mark = el('span', '', 'indicator');
            mark.append(icon(kindIcon(n.kind)));
            t.append(mark, el('span', n.id, 'node-name'));
            const state = el('div', own(workspaceState.states, n.id) || 'Ready', 'state');
            state.dataset.state = own(workspaceState.states, n.id) || 'ready';
            card.append(t, el('div', n.kind.replaceAll('_', ' '), 'kind'), state);
            if (n.kind !== 'input') {
                const b = el('button', '', 'port in');
                b.dataset.node = n.id;
                b.setAttribute('aria-label', 'Input ' + n.id + ' · ' + (n.input_schema?.type || 'records'));
                b.title = 'Input: ' + (n.input_schema?.type || 'records');
                card.append(b);
            }
            if (n.kind !== 'output') {
                const b = el('button', '', 'port out');
                b.setAttribute('aria-label', 'Connect from ' + n.id + ' · ' + (n.output_schema?.type || 'records'));
                b.title = 'Output: ' + (n.output_schema?.type || 'records');
                b.onpointerdown = e => dragPort(e, n.id);
                card.append(b);
            }
            card.onclick = () => {
                workspaceState.selected = n.id;
                for (const c of nodes.children)
                    c.classList.toggle('selected', c.dataset.node === workspaceState.selected);
                inspect();
            };
            card.onkeydown = e => {
                if (e.key === 'Enter') {
                    workspaceState.selected = n.id;
                    render();
                    inspect();
                }
            };
            card.onpointerdown = e => {
                if (e.target.closest('button') || e.button !== 0)
                    return;
                e.stopPropagation();
                workspaceState.selected = n.id;
                for (const c of nodes.children)
                    c.classList.toggle('selected', c === card);
                inspect();
                const start = local(e), original = [...p];
                let moved = false;
                card.setPointerCapture(e.pointerId);
                card.onpointermove = ev => {
                    const q = local(ev);
                    if (!moved && Math.hypot(q[0] - start[0], q[1] - start[1]) < 3)
                        return;
                    if (!moved) {
                        checkpoint();
                        moved = true;
                    }
                    p[0] = original[0] + q[0] - start[0];
                    p[1] = original[1] + q[1] - start[1];
                    card.style.left = p[0] + 'px';
                    card.style.top = p[1] + 'px';
                    scheduleEdges(n.id);
                };
                card.onpointerup = card.onpointercancel = () => {
                    card.onpointermove = null;
                    card.onpointerup = null;
                    card.onpointercancel = null;
                    updateIncident(n.id);
                    miniDraw();
                    if (moved)
                        changed();
                };
            };
            nodes.append(card);
        }
        redrawEdges();
        miniDraw();
        transform();
        $('summary').textContent = `${workspaceState.draft.pipeline.nodes.length} nodes · ${workspaceState.draft.pipeline.nodes.reduce((a, n) => a + n.depends_on.length, 0)} connections`;
    }
    canvas.onpointerdown = e => {
        if (e.target !== canvas && e.target !== world && e.target !== nodes && e.target !== edges)
            return;
        const start = [e.clientX - workspaceState.view.x, e.clientY - workspaceState.view.y];
        canvas.setPointerCapture(e.pointerId);
        canvas.onpointermove = ev => { workspaceState.view.x = ev.clientX - start[0]; workspaceState.view.y = ev.clientY - start[1]; transform(); };
        canvas.onpointerup = canvas.onpointercancel = () => { canvas.onpointermove = null; canvas.onpointerup = null; canvas.onpointercancel = null; };
    };
    canvas.onwheel = e => { e.preventDefault(); const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top; const old = workspaceState.view.z; workspaceState.view.z = Math.min(2.5, Math.max(.25, old * Math.exp(-e.deltaY * .001))); workspaceState.view.x = x - (x - workspaceState.view.x) * workspaceState.view.z / old; workspaceState.view.y = y - (y - workspaceState.view.y) * workspaceState.view.z / old; transform(); };
    return { render, fit, transform };
}
