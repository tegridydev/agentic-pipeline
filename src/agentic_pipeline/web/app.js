import { canConnect, edgeAdjacency } from './graph.js';
const $ = (id) => document.getElementById(id);
const el = (tag, text = '', cls = '') => { const e = document.createElement(tag); e.textContent = text; e.className = cls; return e; };
// Small, locally authored outline symbols. No icon library or remote assets.
const iconPaths = {
    menu: ['M4 6h16M4 12h16M4 18h16'],
    home: ['M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z'],
    workflow: ['M3 3h7v7H3zM14 14h7v7h-7zM7 10v7h7M17 14V7h-7'],
    clock: ['M12 2a10 10 0 1 0 0 20a10 10 0 1 0 0-20M12 6v6l4 2'],
    activity: ['M3 4v16h18M5 14l5-5 4 4 7-8'],
    data: ['M4 6c0-4 16-4 16 0s-16 4-16 0v12c0 4 16 4 16 0V6M4 12c0 4 16 4 16 0'],
    cpu: ['M6 6h12v12H6zM9 9h6v6H9zM9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4'],
    memory: ['M3 7h18v10H3zM6 10v4M10 10v4M14 10v4M18 10v4M6 17v3M10 17v3M14 17v3M18 17v3'],
    settings: ['M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.5 1.5M16.9 16.9l1.5 1.5M5.6 18.4l1.5-1.5M16.9 7.1l1.5-1.5M12 5a7 7 0 1 0 0 14a7 7 0 1 0 0-14M12 9a3 3 0 1 0 0 6a3 3 0 1 0 0-6'],
    shield: ['M12 3l8 3v6c0 5-4 8-8 10-4-2-8-5-8-10V6zM8 12l3 3 5-6'],
    input: ['M4 3h16v18H4zM7 12h10M13 8l4 4-4 4'],
    output: ['M4 3h16v18H4zM7 12h10M13 8l4 4-4 4'],
    spark: ['M12 2l2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z'],
    layers: ['M12 3l9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5'],
    folder: ['M3 5h7l2 3h9v12H3z'],
    play: ['M8 5l12 7-12 7z'],
    save: ['M4 3h13l3 3v15H4zM8 3v7h8V3M8 21v-7h8v7'],
    undo: ['M4 10h10a6 6 0 1 1 0 12M4 10l5-5M4 10l5 5'],
    redo: ['M20 10H10a6 6 0 1 0 0 12M20 10l-5-5M20 10l-5 5'],
    check: ['M4 12l5 5L20 6'],
    plus: ['M12 5v14M5 12h14'],
    download: ['M12 3v12M7 10l5 5 5-5M4 17v4h16v-4'],
    pause: ['M8 5v14M16 5v14'],
    stop: ['M5 5h14v14H5z'],
};
function icon(name) {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    svg.classList.add('icon');
    for (const d of iconPaths[name] ?? iconPaths.layers) {
        const path = document.createElementNS(ns, 'path');
        path.setAttribute('d', d);
        svg.append(path);
    }
    return svg;
}
const btn = (text, fn, cls = '') => {
    const e = el('button', text, cls);
    e.type = 'button';
    // Busy state is separate from semantic disabled state set by runtime probes.
    let busy = false;
    e.onclick = () => { if (e.disabled || busy)
        return; busy = true; e.setAttribute('aria-busy', 'true'); Promise.resolve().then(fn).catch(report).finally(() => { busy = false; e.removeAttribute('aria-busy'); }); };
    return e;
};
function withIcon(button, name) { button.prepend(icon(name)); return button; }
function pill(text) { const v = el('span', text.replaceAll('_', ' '), 'pill'); v.dataset.state = text.toLowerCase(); return v; }
function empty(parent, title, detail, symbol = 'folder') { const box = el('div', '', 'empty'); const copy = el('div'); copy.append(el('strong', title), el('span', detail)); box.append(icon(symbol), copy); parent.append(box); return box; }
const fragment = new URLSearchParams(location.hash.slice(1));
const token = fragment.get('session') || sessionStorage.getItem('pipeline-session') || '';
if (fragment.has('session')) {
    sessionStorage.setItem('pipeline-session', token);
    history.replaceState(null, '', location.pathname);
}
async function api(path, data) {
    const r = await fetch('/api/v1' + path, { method: data === undefined ? 'GET' : 'POST', credentials: 'omit', cache: 'no-store', redirect: 'error', referrerPolicy: 'no-referrer', headers: { Authorization: 'Bearer ' + token, ...(data === undefined ? {} : { 'Content-Type': 'application/json' }) }, body: data === undefined ? undefined : JSON.stringify(data) });
    const v = await r.json();
    if (!r.ok)
        throw new Error(v.error || 'Request failed');
    return v;
}
function message(s, bad = false) { $('message').textContent = s; $('message').title = s; $('message').className = bad ? 'error' : ''; }
function report(e) { message(e instanceof Error ? e.message : String(e), true); }
let healthReport = null;
let catalog = { kinds: [], objectives: [], models: [] };
let draft = { pipeline: { id: 'workflow', nodes: [] }, positions: {} };
let selected = '';
let page = 'Home';
let status = { active: null, busy: false, error: null, worker: false, worker_error: null };
let states = {};
let historyStack = [];
let redoStack = [];
let view = { x: 35, y: 40, z: 1 };
let lastRun = null;
let graphRefresh = () => { };
let fitOnOpen = true;
let revision = null;
let preferences = { theme: 'Mocha', start_managed: true };
let editCount = 0, savedCount = 0;
let saveTimer;
let saving = null;
let saveFailed = false;
function draftBadge() { const indicator = $('draft-state'); if (indicator) {
    indicator.textContent = saveFailed ? 'Draft not saved' : saving ? 'Saving draft…' : editCount !== savedCount ? 'Unsaved draft' : revision ? 'Draft saved' : 'No draft';
    indicator.classList.toggle('error', saveFailed);
} }
function changed() { editCount++; saveFailed = false; window.clearTimeout(saveTimer); saveTimer = window.setTimeout(() => void saveDraft().catch(report), 700); draftBadge(); }
async function saveDraft() {
    window.clearTimeout(saveTimer);
    if (saving) {
        await saving;
        if (editCount !== savedCount)
            return saveDraft();
        return;
    }
    if (editCount === savedCount)
        return;
    const generation = editCount;
    const snapshot = structuredClone(draft);
    saving = (async () => { try {
        const r = await api('/draft', { revision, draft: snapshot });
        revision = r.revision;
        savedCount = generation;
        saveFailed = false;
    }
    catch (e) {
        saveFailed = true;
        throw e;
    }
    finally {
        saving = null;
        draftBadge();
    } })();
    draftBadge();
    await saving;
    if (editCount !== savedCount)
        await saveDraft();
}
window.addEventListener('beforeunload', e => { if (editCount !== savedCount) {
    e.preventDefault();
    e.returnValue = '';
} });
const clone = () => structuredClone(draft);
const own = (obj, key) => Object.hasOwn(obj, key) ? obj[key] : undefined;
function checkpoint() {
    historyStack.push(clone());
    if (historyStack.length > 50)
        historyStack.shift();
    redoStack = [];
    changed();
}
function undo() {
    const p = historyStack.pop();
    if (p) {
        redoStack.push(clone());
        draft = p;
        selected = '';
        changed();
        studio();
    }
}
function redo() {
    const p = redoStack.pop();
    if (p) {
        historyStack.push(clone());
        draft = p;
        selected = '';
        changed();
        studio();
    }
}
function field(parent, label, value = '', type = 'text') { const wrap = el('div', '', 'field'); const l = el('label', label); const i = el('input'); i.type = type; i.value = value; i.setAttribute('aria-label', label); l.append(i); wrap.append(l); parent.append(wrap); return i; }
function choice(parent, label, values, value = '') {
    const wrap = el('div', '', 'field');
    const l = el('label', label);
    const s = el('select');
    s.setAttribute('aria-label', label);
    for (const v of values) {
        const o = el('option', v);
        o.value = v;
        s.append(o);
    }
    if (values.includes(value))
        s.value = value;
    l.append(s);
    wrap.append(l);
    parent.append(wrap);
    return s;
}
function area(parent, label, value = '') { const w = el('div', '', 'field'); const l = el('label', label); const t = el('textarea'); t.value = value; t.setAttribute('aria-label', label); l.append(t); w.append(l); parent.append(w); return t; }
function panel(parent, title, symbol = 'layers') { const p = el('section', '', 'panel'); const heading = el('h2', title); heading.prepend(icon(symbol)); p.append(heading); parent.append(p); return p; }
function screen(title, subtitle) { const p = el('div', '', 'page'); p.dataset.view = page; const heading = el('div', '', 'page-heading'); const copy = el('div'); copy.append(el('h1', title), el('div', subtitle, 'muted')); heading.append(copy); p.append(heading); $('main').replaceChildren(p); return p; }
function pre(parent, v) { const p = el('pre', typeof v === 'string' ? v : JSON.stringify(v, null, 2)); parent.append(p); return p; }
function layout() {
    const depths = new Map();
    const byId = new Map(draft.pipeline.nodes.map(n => [n.id, n]));
    const counts = new Map();
    function depth(n, trail = new Set()) {
        if (depths.has(n.id))
            return depths.get(n.id);
        if (trail.has(n.id))
            return 0;
        const d = Math.max(0, ...n.depends_on.map(id => { const dep = byId.get(id); return dep ? 1 + depth(dep, new Set([...trail, n.id])) : 0; }));
        depths.set(n.id, d);
        return d;
    }
    for (const n of draft.pipeline.nodes) {
        const d = depth(n);
        const i = counts.get(d) || 0;
        counts.set(d, i + 1);
        draft.positions[n.id] = [35 + d * 240, 35 + i * 144];
    }
}
function setDraft(d) { checkpoint(); draft = d; states = {}; selected = ''; lastRun = null; view = { x: 10, y: 20, z: 1 }; show('Studio'); }
function connect(src, dst) {
    if (!canConnect(draft.pipeline.nodes, src, dst))
        throw Error('Invalid connection or cycle');
    const b = draft.pipeline.nodes.find(n => n.id === dst);
    if (b.depends_on.includes(src))
        return;
    checkpoint();
    b.depends_on.push(src);
    graphRefresh();
}
function duplicateNode() {
    const n = draft.pipeline.nodes.find(n => n.id === selected);
    if (!n)
        return;
    if (draft.pipeline.nodes.length >= 256)
        throw Error('Workflow node limit reached');
    checkpoint();
    let i = 1;
    while (draft.pipeline.nodes.some(x => x.id === n.kind + '-copy-' + i))
        i++;
    const copy = structuredClone(n);
    copy.id = n.kind + '-copy-' + i;
    if (copy.kind === 'output' && typeof copy.config.path === 'string') {
        const original = copy.config.path;
        const dot = original.lastIndexOf('.');
        copy.config.path = dot > original.lastIndexOf('/') ? original.slice(0, dot) + '-' + copy.id + original.slice(dot) : original + '-' + copy.id;
    }
    const pos = own(draft.positions, n.id) || [30, 30];
    draft.pipeline.nodes.push(copy);
    draft.positions[copy.id] = [pos[0] + 40, pos[1] + 132];
    selected = copy.id;
    studio();
}
function removeNode() {
    if (!selected)
        return;
    checkpoint();
    draft.pipeline.nodes = draft.pipeline.nodes.filter(n => n.id !== selected);
    for (const n of draft.pipeline.nodes) {
        n.depends_on = n.depends_on.filter(x => x !== selected);
        if (n.when?.node === selected)
            n.when = null;
    }
    delete draft.positions[selected];
    selected = '';
    studio();
}
function kindIcon(k) { return k === 'input' ? 'input' : k === 'output' ? 'output' : k === 'agent' ? 'spark' : k === 'approval' || k === 'validate' ? 'shield' : k === 'hybrid_retrieve' ? 'memory' : 'layers'; }
function kindColor(k) { return k === 'input' ? 'var(--blue)' : k === 'output' ? 'var(--teal)' : k === 'agent' ? 'var(--accent)' : k === 'approval' || k === 'validate' ? 'var(--yellow)' : 'var(--green)'; }
function defaults(k) {
    switch (k) {
        case 'input': return { format: 'inline', records: [{ text: 'Example' }] };
        case 'output': return { path: 'output/result.jsonl' };
        case 'agent': return { model: catalog.models.find(x => x !== 'tiny-classifier') || 'configure-model', objective: 'Analyse the supplied data', schema: { type: 'object', properties: { text: { type: 'string' } }, required: ['text'] }, tools: [] };
        case 'hybrid_retrieve': return { model: catalog.embedding_models?.[0] || 'configure-embedding', query: 'Search your documents', limit: 5, max_items: 128, semantic_weight: .7 };
        case 'filter': return { field: 'text', equals: '' };
        case 'select': return { fields: ['text'] };
        case 'rename': return { mapping: { text: 'value' } };
        case 'bundle': return { max_items: 100 };
        case 'join': return { left_key: 'id', right_key: 'id', mode: 'inner', max_right_records: 10000 };
        case 'validate': return { schema: { type: 'object' } };
        default: return {};
    }
}
const deterministic = new Set(['Clean and deduplicate', 'Profile data', 'Convert format', 'Fingerprint records']);
const formats = { 'JSON Lines': 'jsonl', 'JSON': 'json', 'CSV': 'csv', 'TSV': 'tsv', 'Markdown': 'md', 'Plain text': 'txt', 'HTML': 'html', 'SQLite': 'sqlite' };
function healthSummary(parent, report) {
    const row = el('div', '', 'healthbar');
    row.append(icon('shield'), el('span', !report.ready ? 'Check workspace' : report.security_runtime?.meets_reviewed_floors === false ? 'Security update required — development mode' : 'Workspace ready', report.ready && report.security_runtime?.meets_reviewed_floors !== false ? 'good' : 'error'), el('small', `${report.platform} · ${report.architecture} · Python ${report.python}`), btn('System health', () => show('Settings')));
    parent.append(row);
}
function metric(parent, id, label, symbol, color, destination) {
    const card = btn('', () => show(destination), 'metric');
    card.style.setProperty('--metric-color', color);
    const mark = el('span', '', 'metric-icon');
    mark.append(icon(symbol));
    const copy = el('span', '', 'metric-copy');
    const value = el('span', '—', 'metric-value');
    value.id = 'metric-' + id;
    const detail = el('span', '', 'metric-detail');
    detail.id = 'metric-detail-' + id;
    copy.append(el('small', label), value, detail);
    card.append(mark, copy);
    parent.append(card);
}
function updateOverview() {
    const set = (id, value, detail) => { const v = document.getElementById('metric-' + id), d = document.getElementById('metric-detail-' + id); if (v)
        v.textContent = value; if (d)
        d.textContent = detail; };
    const models = catalog.models.filter(x => x !== 'tiny-classifier').length + (catalog.embedding_models?.length || 0);
    set('draft', String(draft.pipeline.nodes.length), 'Nodes in current draft');
    set('models', String(models), 'Configured inference connections');
    set('worker', status.worker ? 'Active' : 'Stopped', 'Automation worker');
    set('execution', status.busy ? 'Running' : status.active ? 'Recent run' : 'Idle', 'Local execution');
}
function column(parent, label, symbol) { const col = el('div', '', 'home-column'); const title = el('div', label, 'column-label'); title.prepend(icon(symbol)); col.append(title); parent.append(col); return col; }
async function home() {
    catalog = await api('/nodes');
    if (page !== 'Home')
        return;
    const p = screen('Overview', 'Create a workflow, inspect your local environment and automate your data.');
    p.classList.add('home');
    const metrics = el('div', '', 'overview-metrics');
    p.append(metrics);
    metric(metrics, 'draft', 'Workflow', 'workflow', 'var(--blue)', 'Studio');
    metric(metrics, 'models', 'AI connections', 'cpu', 'var(--accent)', 'Connections');
    metric(metrics, 'worker', 'Automations', 'clock', 'var(--teal)', 'Automations');
    metric(metrics, 'execution', 'Execution', 'activity', 'var(--green)', 'Executions');
    updateOverview();
    if (healthReport)
        healthSummary(p, healthReport);
    const grid = el('div', '', 'homegrid');
    p.append(grid);
    const form = column(grid, 'Source & objective', 'input');
    const a = panel(form, '01 · Your data', 'data');
    const mode = choice(a, 'Source', ['Paste text', 'JSON records', 'Workspace file', 'Workspace folder', 'Existing artifact'], 'Paste text');
    const input = area(a, 'Input', '');
    input.placeholder = 'Paste your data here';
    const file = el('input');
    file.type = 'file';
    file.setAttribute('aria-label', 'Import data file');
    a.append(file, el('small', 'Import up to 1 MiB. Larger files can be placed in your workspace input folder.'));
    const patterns = field(a, 'Include filename patterns', '*.csv, *.txt, *.md');
    const recursive = choice(a, 'Include subfolders', ['No', 'Yes']);
    const folderFields = () => { for (const f of [patterns, recursive])
        f.closest('.field')?.classList.toggle('hidden', mode.value !== 'Workspace folder'); };
    folderFields();
    mode.onchange = () => { folderFields(); input.value = ''; input.placeholder = mode.value === 'Workspace file' ? 'input/my-data.csv' : mode.value === 'Workspace folder' ? 'input/documents' : mode.value === 'Existing artifact' ? 'Artifact SHA-256 digest' : mode.value === 'JSON records' ? '[{"text":"Example"}]' : 'Paste your data here'; };
    file.onchange = () => { void (async () => { const f = file.files?.[0]; if (!f)
        return; if (f.size > 1048576)
        throw Error('File exceeds browser import limit; use a workspace path'); const bytes = new Uint8Array(await f.arrayBuffer()); let raw = ''; for (let i = 0; i < bytes.length; i += 8192)
        raw += String.fromCharCode(...bytes.subarray(i, i + 8192)); const r = await api('/import', { name: f.name, content: btoa(raw) }); mode.value = 'Workspace file'; folderFields(); input.value = r.path; message('File imported'); })().catch(report); };
    const b = panel(form, '02 · Objective', 'spark');
    const objective = choice(b, 'What should happen?', catalog.objectives, 'Clean and deduplicate');
    const instruction = area(b, 'Instructions / question');
    instruction.placeholder = 'Describe the output you need';
    const model = choice(b, 'Model', catalog.models);
    const scope = choice(b, 'Process', ['Each record', 'Whole collection']);
    const modelHint = el('small', '');
    b.append(modelHint);
    function objectiveChanged() {
        const needsModel = !deterministic.has(objective.value);
        const classifier = objective.value === 'Classify records';
        model.closest('.field')?.classList.toggle('hidden', !needsModel);
        scope.closest('.field')?.classList.toggle('hidden', objective.value !== 'Custom objective');
        instruction.closest('.field')?.classList.toggle('hidden', deterministic.has(objective.value) || classifier);
        if (needsModel && !classifier && model.value === 'tiny-classifier')
            model.value = catalog.models.find(x => x !== 'tiny-classifier') || 'tiny-classifier';
        modelHint.textContent = !needsModel ? 'No AI model required.' : classifier ? 'The built-in offline classifier is available.' : model.value === 'tiny-classifier' ? 'Connect an instruction-following model in Connections.' : 'Uses the selected model.';
    }
    objective.onchange = objectiveChanged;
    model.onchange = objectiveChanged;
    objectiveChanged();
    const outputColumn = column(grid, 'Build & run', 'workflow');
    const c = panel(outputColumn, '03 · Output', 'output');
    const name = field(c, 'Workflow name', 'workflow');
    const format = choice(c, 'Output format', Object.keys(formats));
    const advanced = el('details');
    advanced.append(el('summary', 'Output path (advanced)'));
    c.append(advanced);
    const dest = field(advanced, 'Workspace destination', 'output/workflow.jsonl');
    const setDestination = () => { const safe = name.value.trim() || 'workflow'; dest.value = 'output/' + safe + '.' + formats[format.value]; };
    name.onchange = setDestination;
    format.onchange = setDestination;
    const actions = el('div', '', 'row actions');
    c.append(actions);
    async function build(generate = false) {
        if (!input.value.trim())
            throw Error('Add input data first');
        const source = mode.value === 'Paste text' ? { format: 'inline', text: input.value } : mode.value === 'JSON records' ? { format: 'inline', records: JSON.parse(input.value) } : mode.value === 'Existing artifact' ? { format: 'artifact', digest: input.value.trim() } : mode.value === 'Workspace folder' ? { path: input.value.trim(), format: 'directory', include: patterns.value.split(',').map(x => x.trim()).filter(Boolean), recursive: recursive.value === 'Yes' } : { path: input.value.trim() };
        const selectedModel = generate ? (catalog.models.find(x => x === model.value && x !== 'tiny-classifier') || catalog.models.find(x => x !== 'tiny-classifier') || 'tiny-classifier') : model.value;
        message(generate ? 'Requesting local model proposal…' : 'Building workflow…');
        setDraft(await api(generate ? '/generate' : '/plan', { source, objective: objective.value, destination: dest.value, model: selectedModel, instruction: instruction.value, scope: scope.value, name: name.value }));
        message('Workflow ready to review');
    }
    actions.append(withIcon(btn('Build workflow', () => build(), 'primary'), 'workflow'), btn('Draft with AI', () => { if (!instruction.value.trim())
        throw Error('Choose Custom objective and describe what you need'); return build(true); }));
    const next = panel(outputColumn, 'Quick start', 'play');
    const hasAI = catalog.models.some(x => x !== 'tiny-classifier');
    next.append(el('p', hasAI ? 'Local AI connection configured. Choose an objective to start.' : 'Start with the offline sample, or set up local AI for custom objectives.', 'muted'), btn('Try sample workflow', async () => { setDraft(await api('/plan', { source: { format: 'inline', records: [{ name: '  Ada  ' }, { name: 'Ada' }, { name: 'Lin' }] }, objective: 'Clean and deduplicate', destination: 'output/sample-' + Date.now() + '.jsonl', name: 'sample' })); }), btn('Local AI setup', () => show('Connections')));
    const side = column(grid, 'Workspace activity', 'activity');
    const saved = panel(side, 'Your workflows', 'folder');
    if (draft.pipeline.nodes.length)
        saved.append(btn('Continue current draft', () => show('Studio'), 'primary'), el('small', draft.pipeline.id + ' · ' + draft.pipeline.nodes.length + ' nodes'));
    const definitionFile = el('input');
    definitionFile.type = 'file';
    definitionFile.accept = '.json,application/json';
    definitionFile.setAttribute('aria-label', 'Import workflow definition');
    definitionFile.onchange = () => { void (async () => { const f = definitionFile.files?.[0]; if (!f)
        return; if (f.size > 1000000)
        throw Error('Workflow definition too large'); setDraft(await api('/definitions/import', { pipeline: JSON.parse(await f.text()) })); message('Workflow imported'); })().catch(report); };
    const [names, files] = await Promise.all([api('/workflows'), api('/workflow-files')]);
    if (!names.length && !files.length)
        empty(saved, 'No saved workflows', 'Build a workflow or import an existing definition.', 'workflow');
    for (const n of names) {
        const row = el('div', '', 'listrow');
        row.append(el('span', n, 'grow'), btn('Open', async () => setDraft(await api('/workflows/' + encodeURIComponent(n)))));
        saved.append(row);
    }
    for (const path of files) {
        const row = el('div', '', 'listrow');
        row.append(el('span', path.slice('pipelines/'.length), 'grow'), btn('Open', async () => setDraft(await api('/workflow-files/open', { path }))));
        saved.append(row);
    }
    saved.append(el('small', 'Import an existing workflow'), definitionFile);
    const recent = panel(side, 'Recent executions', 'activity');
    try {
        const runs = await api('/runs');
        if (!recent.isConnected)
            return;
        const shown = runs.slice(0, 12);
        if (!shown.length)
            empty(recent, 'No executions yet', 'Run a sample or your own workflow to see its results.', 'activity');
        else {
            const strip = el('div', '', 'run-strip');
            strip.setAttribute('aria-label', 'Recent execution statuses');
            for (const run of shown) {
                const segment = el('span');
                segment.style.flex = '1';
                segment.style.background = run.status === 'completed' ? 'var(--green)' : run.status === 'failed' || run.status === 'cancelled' || run.status === 'completed_with_errors' ? 'var(--red)' : run.status === 'running' ? 'var(--accent)' : 'var(--yellow)';
                segment.title = run.pipeline + ' · ' + run.status;
                strip.append(segment);
            }
            recent.append(strip, el('small', 'Latest ' + shown.length + ' ' + (shown.length === 1 ? 'execution' : 'executions')));
            const list = el('div', '', 'run-list');
            for (const run of shown.slice(0, 5)) {
                const row = el('div', '', 'listrow');
                row.append(el('span', run.pipeline, 'grow'), pill(run.status));
                list.append(row);
            }
            recent.append(list);
        }
        recent.append(btn('View executions', () => show('Executions')));
    }
    catch (e) {
        recent.append(el('small', 'Execution history unavailable.', 'error'));
        report(e);
    }
}
function studio() {
    const host = el('div', '', 'studio');
    $('main').replaceChildren(host);
    const bar = el('div', '', 'toolbar');
    host.append(bar);
    const title = el('input');
    title.value = draft.pipeline.id;
    title.setAttribute('aria-label', 'Workflow name');
    title.style.width = '145px';
    title.onchange = () => { checkpoint(); draft.pipeline.id = title.value; };
    const keep = el('input');
    keep.type = 'checkbox';
    keep.checked = true;
    const keepLabel = el('label', 'Auto-rename outputs', 'keep-output');
    keepLabel.prepend(keep);
    keepLabel.title = 'If an output already exists, create a new filename without changing the saved workflow';
    bar.append(btn('Nodes', () => togglePanel('library')), btn('Settings', () => togglePanel('inspector')), title, btn('Save draft', async () => { await saveDraft(); message('Draft saved in your workspace'); }), btn('Save workflow', async () => { const names = await api('/workflows'); if (names.includes(draft.pipeline.id) && !confirm('Replace saved workflow ' + draft.pipeline.id + '?'))
        return; await api('/workflows', { name: draft.pipeline.id, ...draft, replace: names.includes(draft.pipeline.id) }); await saveDraft(); message('Workflow saved'); }), btn('Export JSON', () => { const url = URL.createObjectURL(new Blob([JSON.stringify(draft.pipeline, null, 2)], { type: 'application/json' })); const a = el('a'); a.href = url; a.download = draft.pipeline.id + '.json'; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); }), btn('Validate', async () => { await api('/validate', { pipeline: draft.pipeline }); message('Workflow is valid'); }), btn('Layout', () => { checkpoint(); layout(); fit(); graphRefresh(); }), btn('Undo', undo), btn('Redo', redo), btn('Run', async () => { const external = draft.pipeline.local_only === false; if (external && !confirm('This workflow permits external data transmission. Continue?'))
        return; if (!draft.pipeline.nodes.length)
        throw Error('Create a workflow first'); await saveDraft(); const started = await api('/run', { pipeline: draft.pipeline, allow_external: external, fresh_outputs: keep.checked }); states = {}; lastRun = null; graphRefresh(); message(Object.keys(started.renamed || {}).length ? 'Execution requested · using new output filenames' : 'Execution requested'); }, 'primary'), keepLabel, btn('Pause', async () => {
        if (!status.active)
            throw Error('No run selected');
        await api('/control', { id: status.active, action: 'pause' });
    }), btn('Cancel', async () => {
        if (!status.active)
            throw Error('No run selected');
        await api('/control', { id: status.active, action: 'cancel' });
    }));
    // Group related commands without replacing any existing event handler.
    const controls = [...bar.children];
    function togglePanel(which) { const collapsed = host.classList.toggle('hide-' + which); const control = controls[which === 'library' ? 0 : 1]; control?.setAttribute('aria-expanded', String(!collapsed)); }
    controls[0]?.setAttribute('aria-expanded', 'true');
    controls[1]?.setAttribute('aria-expanded', 'true');
    controls[0]?.setAttribute('aria-controls', 'node-library');
    controls[1]?.setAttribute('aria-controls', 'node-inspector');
    const groups = [[0, 1, 2, 10], [3, 4, 5, 6], [7, 8, 9], [11, 12, 13]];
    const symbols = { 0: 'layers', 1: 'settings', 3: 'save', 4: 'save', 5: 'download', 6: 'check', 7: 'workflow', 8: 'undo', 9: 'redo', 10: 'play', 12: 'pause', 13: 'stop' };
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
    const library = el('aside', '', 'library');
    library.id = 'node-library';
    host.append(library);
    library.append(el('div', 'Node library', 'sectionlabel'));
    const search = el('input');
    search.placeholder = 'Search nodes';
    search.setAttribute('aria-label', 'Search node library');
    library.append(search);
    const kinds = el('div');
    library.append(kinds);
    function fill() {
        kinds.replaceChildren();
        const grouped = { Sources: ['input'], Agents: ['agent'], Logic: ['merge', 'bundle', 'identity', 'join'], Validation: ['approval', 'validate'], Outputs: ['output'], Processors: catalog.kinds.filter(x => !['input', 'agent', 'merge', 'bundle', 'identity', 'join', 'approval', 'validate', 'output'].includes(x)) };
        for (const [label, items] of Object.entries(grouped)) {
            const matches = items.filter(x => catalog.kinds.includes(x) && x.replaceAll('_', ' ').includes(search.value.toLowerCase().replaceAll('_', ' ')));
            if (!matches.length)
                continue;
            kinds.append(el('div', label, 'sectionlabel'));
            for (const k of matches) {
                const b = btn(k.replaceAll('_', ' '), () => {
                    if (draft.pipeline.nodes.length >= 256)
                        throw Error('Workflow node limit reached');
                    checkpoint();
                    let i = 1;
                    while (draft.pipeline.nodes.some(n => n.id === k + '-' + i))
                        i++;
                    const id = k + '-' + i;
                    draft.pipeline.nodes.push({ id, kind: k, depends_on: [], config: defaults(k) });
                    draft.positions[id] = [(100 - view.x) / view.z, (100 - view.y) / view.z];
                    selected = id;
                    graphRefresh();
                    inspect();
                });
                b.prepend(icon(kindIcon(k)));
                b.style.color = kindColor(k);
                kinds.append(b);
            }
        }
    }
    search.oninput = fill;
    fill();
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
    const inspector = el('aside', '', 'inspector');
    inspector.id = 'node-inspector';
    host.append(inspector);
    const mini = document.createElementNS(ns, 'svg');
    mini.classList.add('minimap');
    canvas.append(mini);
    const zoom = el('div', '', 'zoom');
    canvas.append(zoom);
    const zoomLevel = el('span', '100%', 'zoom-level');
    zoom.append(btn('−', () => { view.z = Math.max(.25, view.z / 1.2); transform(); }), btn('+', () => { view.z = Math.min(2.5, view.z * 1.2); transform(); }), btn('Fit', () => { fit(); transform(); }), zoomLevel);
    function transform() { zoomLevel.textContent = Math.round(view.z * 100) + '%'; world.style.transform = `translate(${view.x}px,${view.y}px) scale(${view.z})`; canvas.style.backgroundPosition = `${view.x}px ${view.y}px`; canvas.style.backgroundSize = `${20 * view.z}px ${20 * view.z}px`; }
    function fit() {
        if (!draft.pipeline.nodes.length)
            return;
        const pts = Object.values(draft.positions);
        const minX = Math.min(...pts.map(p => p[0])), minY = Math.min(...pts.map(p => p[1])), maxX = Math.max(...pts.map(p => p[0])) + 190, maxY = Math.max(...pts.map(p => p[1])) + 104;
        view.z = Math.min(1.1, Math.max(.25, Math.min((canvas.clientWidth - 60) / (maxX - minX), (canvas.clientHeight - 70) / (maxY - minY))));
        view.x = 30 - minX * view.z;
        view.y = 30 - minY * view.z;
    }
    function path(a, b) { const dx = Math.max(45, Math.abs(b[0] - a[0]) * .5); return `M${a[0]} ${a[1]} C${a[0] + dx} ${a[1]} ${b[0] - dx} ${b[1]} ${b[0]} ${b[1]}`; }
    const edgeViews = new Map();
    let adjacent = edgeAdjacency(draft.pipeline.nodes);
    function redrawEdges() {
        adjacent = edgeAdjacency(draft.pipeline.nodes);
        const kindsById = new Map(draft.pipeline.nodes.map(n => [n.id, n.kind]));
        const live = new Set();
        for (const n of draft.pipeline.nodes) {
            const b = own(draft.positions, n.id);
            if (!b)
                continue;
            for (const id of n.depends_on) {
                const a = own(draft.positions, id);
                if (!a)
                    continue;
                const key = id + '→' + n.id;
                live.add(key);
                let edge = edgeViews.get(key);
                if (!edge) {
                    edge = document.createElementNS(ns, 'path');
                    edge.classList.add('edge');
                    edge.setAttribute('stroke', kindColor(kindsById.get(id) || ''));
                    edge.addEventListener('dblclick', ev => { ev.stopPropagation(); checkpoint(); n.depends_on = n.depends_on.filter(x => x !== id); if (n.when?.node === id)
                        n.when = null; graphRefresh(); inspect(); });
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
            const a = own(draft.positions, source), b = own(draft.positions, target);
            if (a && b)
                edgeViews.get(source + '→' + target)?.setAttribute('d', path([a[0] + 190, a[1] + 52], [b[0], b[1] + 52]));
        }
    }
    let pendingFrame = 0;
    const pendingNodes = new Set();
    function scheduleEdges(id) { pendingNodes.add(id); if (!pendingFrame)
        pendingFrame = requestAnimationFrame(() => { pendingFrame = 0; for (const n of pendingNodes)
            updateIncident(n); pendingNodes.clear(); }); }
    function miniDraw() {
        mini.replaceChildren();
        const pts = Object.values(draft.positions);
        if (!pts.length)
            return;
        const minX = Math.min(...pts.map(p => p[0])), minY = Math.min(...pts.map(p => p[1])), w = Math.max(...pts.map(p => p[0])) - minX + 190, h = Math.max(...pts.map(p => p[1])) - minY + 104;
        mini.setAttribute('viewBox', `${minX - 20} ${minY - 20} ${w + 40} ${h + 40}`);
        for (const n of draft.pipeline.nodes) {
            const p = own(draft.positions, n.id);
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
    function local(e) { const r = canvas.getBoundingClientRect(); return [(e.clientX - r.left - view.x) / view.z, (e.clientY - r.top - view.y) / view.z]; }
    function dragPort(e, id) {
        e.stopPropagation();
        e.preventDefault();
        const target = e.currentTarget;
        target.setPointerCapture(e.pointerId);
        const p = draft.positions[id];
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
        canvasEmpty.hidden = draft.pipeline.nodes.length > 0;
        nodes.replaceChildren();
        for (const n of draft.pipeline.nodes) {
            const p = own(draft.positions, n.id) ?? (draft.positions[n.id] = [30, 30]);
            const card = el('article', '', 'node' + (selected === n.id ? ' selected' : ''));
            card.style.left = p[0] + 'px';
            card.style.top = p[1] + 'px';
            card.style.setProperty('--node-color', kindColor(n.kind));
            card.tabIndex = 0;
            card.dataset.node = n.id;
            const t = el('div', '', 'title');
            const mark = el('span', '', 'indicator');
            mark.append(icon(kindIcon(n.kind)));
            t.append(mark, el('span', n.id, 'node-name'));
            const state = el('div', own(states, n.id) || 'Ready', 'state');
            state.dataset.state = own(states, n.id) || 'ready';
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
                selected = n.id;
                for (const c of nodes.children)
                    c.classList.toggle('selected', c.dataset.node === selected);
                inspect();
            };
            card.onkeydown = e => {
                if (e.key === 'Enter') {
                    selected = n.id;
                    render();
                    inspect();
                }
            };
            card.onpointerdown = e => {
                if (e.target.closest('button') || e.button !== 0)
                    return;
                e.stopPropagation();
                selected = n.id;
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
                card.onpointerup = card.onpointercancel = () => { card.onpointermove = null; card.onpointerup = null; card.onpointercancel = null; updateIncident(n.id); miniDraw(); if (moved)
                    changed(); };
            };
            nodes.append(card);
        }
        redrawEdges();
        miniDraw();
        transform();
        $('summary').textContent = `${draft.pipeline.nodes.length} nodes · ${draft.pipeline.nodes.reduce((a, n) => a + n.depends_on.length, 0)} connections`;
    }
    function inspect() {
        inspector.replaceChildren(el('div', 'Node settings', 'sectionlabel'));
        const n = draft.pipeline.nodes.find(n => n.id === selected);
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
            const m = choice(inspector, 'Model', [...(catalog.models.includes(String(n.config.model)) ? [] : [String(n.config.model)]), ...catalog.models], String(n.config.model));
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
            const em = choice(inspector, 'Embedding model', [String(n.config.model), ...(catalog.embedding_models || [])], String(n.config.model));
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
        const dep = choice(inspector, 'Connect from', ['', ...draft.pipeline.nodes.filter(x => x.id !== n.id && x.kind !== 'output').map(x => x.id)]);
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
                graphRefresh();
                inspect();
            }));
        inspector.append(btn('Duplicate node', duplicateNode), btn('Delete node', removeNode, 'danger'));
        if (lastRun) {
            inspector.append(btn('Inspect run', () => show('Executions')), btn('Preview node output', async () => {
                const run = await api('/runs/' + lastRun);
                if (run.pipeline !== draft.pipeline.id)
                    throw Error('Latest run belongs to a different workflow');
                const record = run.nodes?.find(x => x.id === n.id);
                if (!record?.artifact)
                    throw Error('No completed output for this node');
                const digest = JSON.parse(record.artifact).digest;
                const value = await api('/artifacts/' + digest);
                const result = el('details');
                result.open = true;
                result.append(el('summary', value.truncated ? 'Output preview (truncated)' : 'Output preview'));
                pre(result, value.preview);
                inspector.append(result);
            }));
        }
    }
    canvas.onpointerdown = e => {
        if (e.target !== canvas && e.target !== world && e.target !== nodes && e.target !== edges)
            return;
        const start = [e.clientX - view.x, e.clientY - view.y];
        canvas.setPointerCapture(e.pointerId);
        canvas.onpointermove = ev => { view.x = ev.clientX - start[0]; view.y = ev.clientY - start[1]; transform(); };
        canvas.onpointerup = canvas.onpointercancel = () => { canvas.onpointermove = null; canvas.onpointerup = null; canvas.onpointercancel = null; };
    };
    canvas.onwheel = e => { e.preventDefault(); const r = canvas.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top; const old = view.z; view.z = Math.min(2.5, Math.max(.25, old * Math.exp(-e.deltaY * .001))); view.x = x - (x - view.x) * view.z / old; view.y = y - (y - view.y) * view.z / old; transform(); };
    graphRefresh = render;
    render();
    inspect();
    if (draft.pipeline.nodes.length && (fitOnOpen || view.z === 1)) {
        fit();
        transform();
    }
    fitOnOpen = false;
}
async function executions() {
    const p = screen('Executions', 'Inspect results, resume eligible runs and review artifacts.');
    const runs = await api('/runs');
    const list = panel(p, 'Run history', 'clock');
    const details = panel(p, 'Run details', 'activity');
    empty(details, 'Select an execution', 'Inspect a run to see its nodes, artifacts and recovery options.', 'activity');
    for (const r of runs) {
        const row = el('div', '', 'listrow');
        row.append(el('span', r.pipeline, 'grow'), pill(r.status), btn('Inspect', async () => {
            const run = await api('/runs/' + r.id);
            details.replaceChildren(el('h2', run.pipeline + ' · ' + run.status));
            for (const n of run.nodes || []) {
                const rr = el('div', '', 'listrow');
                rr.append(el('span', n.id, 'grow'), pill(n.status));
                if (n.artifact) {
                    const a = JSON.parse(n.artifact);
                    rr.append(btn('Preview', async () => {
                        const v = await api('/artifacts/' + a.digest);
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
                details.append(btn('Open workflow', () => { setDraft({ pipeline: run.snapshot, positions: {} }); layout(); studio(); }));
        }));
        list.append(row);
    }
    if (!runs.length)
        empty(list, 'No executions yet', 'Run a workflow to populate your execution history.', 'activity');
}
async function automations() {
    const p = screen('Automations', 'Run workflows on a schedule or file event. Keep the local worker active.');
    const a = panel(p, 'Worker', 'activity');
    const workerPill = pill(status.worker ? 'running' : 'stopped');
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
    const input = choice(b, 'Input node', draft.pipeline.nodes.filter(n => n.kind === 'input').map(n => n.id));
    const triggerFields = () => { minutes.closest('.field')?.classList.toggle('hidden', mode.value !== 'interval'); at.closest('.field')?.classList.toggle('hidden', !['daily', 'weekly'].includes(mode.value)); days.classList.toggle('hidden', mode.value !== 'weekly'); for (const f of [folder, pattern, input])
        f.closest('.field')?.classList.toggle('hidden', !['folder', 'modified'].includes(mode.value)); };
    mode.onchange = triggerFields;
    triggerFields();
    b.append(btn('Create disabled automation', async () => { await api('/automations', { name: name.value, pipeline: draft.pipeline, mode: mode.value, minutes: Number(minutes.value), folder: folder.value, pattern: pattern.value, input_id: input.value, at: at.value, days: weekdays.flatMap((v, i) => v.checked ? [i] : []) }); message('Automation created; enable it when ready'); await automations(); }, 'primary'));
    const c = panel(p, 'Configured automations', 'workflow');
    const configured = await api('/automations');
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
    const attempts = await api('/automations/attempts');
    if (attempts.length)
        pre(d, attempts);
    else
        empty(d, 'No attempts yet', 'Activity appears here when the worker runs a scheduled workflow.', 'clock');
}
async function memory() {
    const p = screen('Memory', 'Inspect scoped data. Memory is never sent to external model providers.');
    const a = panel(p, 'Scope', 'memory');
    const scope = field(a, 'Scope', 'project');
    const query = field(a, 'Query');
    const key = field(a, 'Key');
    const val = area(a, 'JSON value', '"Example fact"');
    const result = panel(p, 'Results', 'data');
    empty(result, 'No query yet', 'Choose a scope and list or search its entries.', 'memory');
    async function refresh(search = false) { result.replaceChildren(el('h2', 'Results')); pre(result, await api(search ? '/memory/search' : '/memory/list', { scope: scope.value, query: query.value })); }
    a.append(btn('List', () => refresh()), btn('Search', () => refresh(true)), btn('Save entry', async () => { await api('/memory/set', { scope: scope.value, key: key.value, value: JSON.parse(val.value) }); await refresh(); }), btn('Delete entry', async () => {
        if (confirm('Delete this memory entry?')) {
            await api('/memory/delete', { scope: scope.value, key: key.value });
            await refresh();
        }
    }));
}
async function settingsPage() {
    const p = screen('Settings', 'Choose local storage independently. Changing a backend does not migrate its data.');
    const data = await api('/storage');
    const settingsGrid = el('div', '', 'setup-columns');
    const systemColumn = column(settingsGrid, 'Workspace health', 'shield');
    const preferenceColumn = column(settingsGrid, 'Preferences & backup', 'settings');
    p.append(settingsGrid);
    const healthPanel = panel(systemColumn, 'System health', 'shield');
    const checks = el('div');
    healthPanel.append(checks);
    async function refreshHealth() { healthReport = await api('/health/check'); checks.replaceChildren(); for (const c of healthReport.checks) {
        const row = el('div', '', 'listrow');
        row.append(el('span', c.name, 'grow'), el('small', c.detail), el('span', c.status === 'pass' ? 'Ready' : c.status === 'optional' ? 'Optional' : c.status === 'warning' ? 'Update required' : 'Needs attention', c.status === 'pass' ? 'good' : c.status === 'optional' ? 'muted' : 'error'));
        checks.append(row);
    } }
    healthPanel.append(btn('Recheck system', refreshHealth));
    await refreshHealth();
    const a = panel(systemColumn, 'Storage', 'data');
    a.append(el('div', 'Execution: ' + data.execution + ' · Artifacts: ' + data.artifacts, 'muted'));
    const controls = {};
    for (const [k, v] of Object.entries(data.options))
        controls[k] = choice(a, k, v, data.settings[k]);
    a.append(btn('Apply storage settings', async () => { await api('/storage', Object.fromEntries(Object.entries(controls).map(([k, v]) => [k, v.value]))); message('Storage settings saved; old backend data retained'); }, 'primary'));
    const backup = panel(preferenceColumn, 'Backup', 'save');
    backup.append(el('small', 'For complete local workspace snapshots, close Studio and all workers, then use the workspace backup command. The journal-only backup below remains available.'));
    pre(backup, 'uv run agentic.py workspace backup /path/new-snapshot --offline-confirm');
    const backupPath = field(backup, 'Backup path', 'output/journal.sqlite');
    backup.append(btn('Back up SQLite journal', async () => { await api('/storage/backup', { path: backupPath.value }); message('Journal backup saved; artifact files are not included'); }));
    const b = panel(preferenceColumn, 'Appearance', 'settings');
    const theme = choice(b, 'Theme', ['Mocha', 'Macchiato', 'Frappé', 'Latte'], preferences.theme);
    const themes = el('div', '', 'theme-options');
    const themeTiles = new Map();
    const themeSamples = [['Mocha', 'Deep dark', '#181825', '#313244', '#cba6f7'], ['Macchiato', 'Cool dark', '#1e2030', '#363a4f', '#c6a0f6'], ['Frappé', 'Soft dark', '#292c3c', '#414559', '#ca9ee6'], ['Latte', 'Light', '#e6e9ef', '#ccd0da', '#8839ef']];
    const syncTheme = () => { applyTheme(theme.value); for (const [name, tile] of themeTiles)
        tile.setAttribute('aria-pressed', String(name === theme.value)); };
    for (const [name, description, background, surface, accent] of themeSamples) {
        const tile = btn('', () => { theme.value = name; syncTheme(); }, 'theme-tile');
        const swatch = el('span', '', 'theme-swatch');
        swatch.style.setProperty('--sample-bg', background);
        swatch.style.setProperty('--sample-surface', surface);
        swatch.style.setProperty('--sample-accent', accent);
        swatch.append(el('span'), el('span'), el('span'));
        const copy = el('span', '', 'theme-copy');
        copy.append(el('strong', name), el('small', description));
        tile.append(swatch, copy);
        tile.setAttribute('aria-pressed', String(theme.value === name));
        themeTiles.set(name, tile);
        themes.append(tile);
    }
    b.append(themes, el('small', 'Preview a palette, then save preferences to keep it.'));
    const launchAI = choice(b, 'Restart previously approved managed AI on launch', ['Yes', 'No'], preferences.start_managed ? 'Yes' : 'No');
    b.append(btn('Save preferences', async () => { preferences = await api('/preferences', { theme: theme.value, start_managed: launchAI.value === 'Yes' }); applyTheme(preferences.theme); message('Preferences saved in workspace'); }));
    theme.onchange = syncTheme;
    preferenceColumn.insertBefore(b, backup);
    a.append(el('small', 'RAM is process-local. FTS5 requires SQLite memory. PostgreSQL and Redis/Valkey require optional drivers and a local server; live verification is pending.'));
}
const gib = (bytes) => bytes === null ? 'Unknown' : (bytes / 1024 ** 3).toFixed(1) + ' GiB';
async function connections() {
    const p = screen('Local AI setup', 'Install a managed model or connect an existing runtime. No account or automatic cloud fallback.');
    const info = await api('/local-ai');
    const overview = panel(p, '01 · Your system', 'cpu');
    const cards = el('div', '', 'setup-metrics');
    for (const [label, value] of [['Platform', info.hardware.os + ' · ' + info.hardware.architecture], ['Memory', gib(info.hardware.ram_bytes)], ['Available RAM', gib(info.hardware.available_ram_bytes)], ['Workspace disk', gib(info.hardware.workspace_free_bytes)]]) {
        const card = el('div', '', 'setup-metric');
        card.append(el('small', label), el('strong', value));
        cards.append(card);
    }
    overview.append(cards, el('small', info.hardware.note));
    const setupColumns = el('div', '', 'setup-columns');
    const managedColumn = column(setupColumns, 'Managed installation', 'download');
    const existingColumn = column(setupColumns, 'Existing runtime', 'cpu');
    p.append(setupColumns);
    const managed = panel(managedColumn, '02 · Recommended: managed local AI', 'download');
    managed.append(el('small', 'Install the reviewed portable Ollama runtime in this workspace. Review the exact runtime and model digests before downloading. No administrator access, global install or hidden service.'));
    const candidates = info.models.filter(m => m.fit === 'candidate' && m.role !== 'Embeddings');
    const pick = choice(managed, 'Model', info.models.filter(m => m.role !== 'Embeddings').map(m => m.tag), candidates.find(m => m.tag === 'granite4.2:3b')?.tag || candidates[0]?.tag || 'granite4.2:3b');
    const fit = el('small');
    managed.append(fit);
    const showFit = () => { const selected = info.models.find(m => m.tag === pick.value); fit.textContent = selected ? selected.role + ' · ~' + selected.download_gb_estimate + ' GB · ' + (selected.fit === 'candidate' ? 'RAM estimate: candidate' : 'Review system memory') + ' · ' + selected.licence : ''; };
    pick.onchange = showFit;
    showFit();
    const review = el('div', '', 'setup-results');
    const live = el('div', '', 'setup-results');
    const progress = el('progress');
    progress.max = 1;
    progress.value = 0;
    const prepare = btn('Prepare installation', async () => {
        if (!confirm('Connect to the official model registry to resolve the selected model manifest? No runtime or model weights will be downloaded yet.'))
            return;
        review.replaceChildren(el('small', 'Resolving model metadata…'));
        const plan = await api('/managed-ai/plan', { tag: pick.value, online_ack: true });
        review.replaceChildren(el('strong', plan.tag + ' · Ollama ' + plan.runtime_version), el('small', gib(plan.model_bytes) + ' model weights · ' + gib(plan.required_free_bytes) + ' free disk required'), el('small', 'Licence: ' + plan.licence));
        const details = el('details');
        details.append(el('summary', 'Reviewed sources and SHA-256 pins'));
        pre(details, { runtime: plan.runtime_source, asset: plan.asset, runtime_sha256: plan.runtime_digest, model: plan.source, manifest_sha256: plan.model_digest });
        review.append(details);
        review.append(btn('Approve & install', async () => { if (!confirm('Download and execute the reviewed runtime and model using your local account? This is an online operation. Review the model licence and source first.'))
            return; await api('/managed-ai/install', { plan_id: plan.id, approved: true }); review.replaceChildren(el('small', 'Installation accepted. Follow progress below.')); await refreshManaged(); }, 'primary'));
    }, 'primary');
    const restart = btn('Start installed AI', async () => { await api('/managed-ai/restart', {}); await refreshManaged(); });
    const stop = btn('Stop / cancel', async () => { await api('/managed-ai/stop', {}); await refreshManaged(); });
    managed.append(prepare, restart, stop, review, progress, live);
    let lastPhase = '';
    async function refreshManaged() {
        const state = await api('/managed-ai/status');
        if (!managed.isConnected)
            return;
        prepare.disabled = state.busy || state.running || !state.platform_supported;
        restart.disabled = state.busy || state.running || !state.installed || !state.platform_supported;
        stop.disabled = !state.busy && !state.running;
        progress.hidden = !state.busy;
        if (state.total && state.total > 0) {
            progress.max = state.total;
            progress.value = state.completed;
        }
        else
            progress.removeAttribute('value');
        live.replaceChildren(el('strong', state.phase, state.error ? 'error' : state.phase === 'Ready' ? 'good' : ''));
        if (state.platform_note)
            live.append(el('small', state.platform_note));
        if (state.error)
            live.append(el('small', state.error, 'error'));
        if (state.connection && state.running && state.phase === 'Ready')
            live.append(el('small', 'Workflow connection: ' + state.connection + ' · ' + (state.tools_verified ? 'Tool probe passed' : 'Tool capability not verified')));
        if (state.phase === 'Ready' && lastPhase !== 'Ready')
            catalog = await api('/nodes');
        lastPhase = state.phase;
    }
    await refreshManaged();
    async function managedPoll() { if (!managed.isConnected)
        return; try {
        await refreshManaged();
    }
    catch (e) {
        report(e);
    } if (managed.isConnected)
        window.setTimeout(() => void managedPoll(), 1500); }
    window.setTimeout(() => void managedPoll(), 1500);
    const step = panel(existingColumn, 'Alternative · Connect an existing runtime', 'cpu');
    const runtime = choice(step, 'Runtime', info.runtimes.map(r => r.id), 'ollama');
    const address = field(step, 'Local API address', info.runtimes[0].url);
    const instructions = el('small', info.runtimes[0].instructions);
    step.append(instructions);
    const key = field(step, 'API token environment variable (optional)');
    runtime.onchange = () => { const r = info.runtimes.find(x => x.id === runtime.value); address.value = r.url; instructions.textContent = r.instructions; results.replaceChildren(); };
    const results = el('div', '', 'setup-results');
    const model = field(step, 'Installed model identifier', '');
    step.append(btn('Find installed models', async () => { results.replaceChildren(el('small', 'Checking the selected local endpoint…')); const data = await api('/local-ai/probe', { runtime: runtime.value, url: address.value, key_env: key.value }); results.replaceChildren(el('small', data.note)); for (const id of data.models) {
        const row = el('div', '', 'listrow');
        row.append(el('span', id, 'grow'), btn('Select', () => { model.value = id; model.focus(); }));
        results.append(row);
    } if (!data.models.length)
        results.append(el('small', 'No models reported. Download or load one in your runtime first.')); }, 'primary'), results);
    step.append(btn('Check llama.cpp readiness', async () => { if (runtime.value !== 'llama.cpp')
        throw Error('Select llama.cpp first'); await api('/local-ai/llama-health', { url: address.value, key_env: key.value }); message('llama.cpp reports ready'); }));
    const lmResults = el('div');
    const lm = el('details');
    lm.append(el('summary', 'LM Studio installed model manager'), btn('List native inventory', async () => { if (runtime.value !== 'lm-studio')
        throw Error('Select LM Studio first'); const inventory = await api('/local-ai/lm-inventory', { url: address.value, key_env: key.value }); lmResults.replaceChildren(); for (const item of inventory) {
        const row = el('div', '', 'listrow');
        row.append(el('span', item.key, 'grow'), el('small', item.loaded ? 'Loaded' : 'Installed'), btn('Load', async () => { if (!confirm('Load this installed model with an 8K context?'))
            return; const response = await api('/local-ai/lm-load', { url: address.value, key_env: key.value, model: item.key, context: 8192, approved: true }); model.value = response.instance_id; message('Model loaded'); }));
        lmResults.append(row);
    } }), lmResults);
    step.append(lm);
    const hub = el('details');
    hub.append(el('summary', 'Need a model? Hardware-aware model catalogue'));
    const list = el('div', '', 'model-hub');
    for (const m of info.models) {
        const card = el('article', '', 'model-card');
        card.append(el('strong', m.tag), el('small', m.role + ' · ' + m.download_gb_estimate + ' GB download'), el('span', m.fit === 'candidate' ? 'RAM estimate: candidate' : 'Review memory before loading', m.fit === 'candidate' ? 'good' : 'muted'), el('small', m.licence));
        const cmd = el('code', m.pull_command);
        card.append(cmd, btn('Use model identifier', () => { runtime.value = 'ollama'; runtime.onchange?.(new Event('change')); model.value = m.tag; const match = info.models.find(x => x.tag === m.tag); if (match) {
            temp.value = match.temperature === null ? '' : String(match.temperature);
            top.value = match.top_p === null ? '' : String(match.top_p);
            purpose.value = m.role === 'Embeddings' ? 'Embeddings' : 'Agent';
        } model.focus(); }));
        list.append(card);
    }
    hub.append(el('small', 'Use managed installation above or download models in your existing runtime. The CLI also supports digest-pinned pulls.'), list);
    step.append(hub);
    const final = panel(existingColumn, '03 · Configure and test', 'check');
    const name = field(final, 'Connection name', 'local-primary');
    const purpose = choice(final, 'Purpose', ['Agent', 'Embeddings']);
    const structured = choice(final, 'Request structured output', ['Yes', 'No']);
    const tools = choice(final, 'Enable tool capability', ['No', 'Yes']);
    const advanced = el('details');
    advanced.append(el('summary', 'Advanced model settings'));
    const temp = field(advanced, 'Temperature (blank = adapter default)', '', 'number');
    const top = field(advanced, 'Top-p (blank = server default)', '', 'number');
    const context = field(advanced, 'Ollama context tokens', '8192', 'number');
    const thinking = choice(advanced, 'Ollama thinking', ['Model default', 'Off', 'On']);
    const residency = choice(advanced, 'Ollama model residency', ['Server default', 'Unload after request', 'Keep 5 minutes']);
    const digest = field(advanced, 'Expected Ollama manifest digest (optional)');
    const timeout = field(advanced, 'Request timeout in seconds', '120', 'number');
    final.append(advanced);
    const ack = el('label', ' I trust this local server and have disabled its cloud/network features.', 'setup-ack');
    const check = el('input');
    check.type = 'checkbox';
    ack.prepend(check);
    final.append(ack, el('small', 'Loopback does not prove offline isolation. For strict offline processing block outbound traffic at OS level. Tool use is still governed by each workflow’s permissions.'));
    final.append(btn('Save connection', async () => { const native = runtime.value === 'ollama'; const embed = purpose.value === 'Embeddings'; await api('/local-ai/connect', { runtime: runtime.value, model: model.value, name: name.value, offline_ack: check.checked, options: { url: address.value, key_env: key.value, structured: !embed && structured.value === 'Yes', tools: !embed && tools.value === 'Yes', embeddings: embed, temperature: temp.value === '' ? null : Number(temp.value), top_p: top.value === '' ? null : Number(top.value), context_tokens: native ? Number(context.value) : 0, thinking: native && thinking.value !== 'Model default' ? thinking.value === 'On' : null, keep_alive_seconds: native && residency.value !== 'Server default' ? (residency.value === 'Unload after request' ? 0 : 300) : null, expected_digest: native ? digest.value : '', require_local_model: native, timeout_seconds: Number(timeout.value) } }); catalog = await api('/nodes'); message('Connection saved. Run a synthetic capability test below.'); await connections(); }, 'primary'));
    const configured = panel(managedColumn, 'Configured models', 'layers');
    for (const n of (await api('/models')).names) {
        const row = el('div', '', 'listrow');
        row.append(el('span', n, 'grow'));
        if (n !== 'tiny-classifier') {
            for (const mode of ['json', 'tool', 'embedding'])
                row.append(btn('Test ' + mode, async () => { const result = await api('/local-ai/test', { name: n, mode }); message(result.passed ? 'Passed ' + mode + ' probe' : 'Failed ' + mode + ' probe', !result.passed); }));
        }
        else
            row.append(el('small', 'Offline classifier · no LLM required'));
        configured.append(row);
    }
    const manual = el('details');
    manual.append(el('summary', 'Advanced · external or custom provider'), el('small', 'External connections require explicit workflow approval. Secrets remain environment-variable references.'));
    const a = panel(manual, 'Manual connection', 'settings');
    const nm = field(a, 'Name', 'custom-model');
    const u = field(a, 'Base URL', 'http://127.0.0.1:8000/v1');
    const md = field(a, 'Model identifier');
    const protocol = choice(a, 'Protocol', ['openai', 'ollama']);
    const ky = field(a, 'Key environment variable');
    const external = choice(a, 'External transmission', ['No', 'Yes']);
    const struct = choice(a, 'Structured output', ['No', 'Yes']);
    const tool = choice(a, 'Tool capability', ['No', 'Yes']);
    a.append(btn('Save manual connection', async () => { if (external.value === 'Yes' && !confirm('Allow this connection to send workflow data to an external provider?'))
        return; await api('/models', { name: nm.value, config: { base_url: u.value, model: md.value, protocol: protocol.value, key_env: ky.value, external: external.value === 'Yes', structured: struct.value === 'Yes', tools: tool.value === 'Yes' } }); catalog = await api('/nodes'); message('Connection saved'); await connections(); }));
    p.append(manual);
}
async function artifacts() {
    const p = screen('Data & artifacts', 'Browse completed immutable artifact previews.');
    const a = panel(p, 'Artifacts', 'data');
    const preview = panel(p, 'Artifact preview', 'output');
    empty(preview, 'Select an artifact', 'Preview verified content without modifying the stored artifact.', 'data');
    const rows = await api('/artifacts');
    if (!rows.some(r => r.artifact))
        empty(a, 'No artifacts yet', 'Completed node outputs appear here after executing a workflow.', 'data');
    for (const r of rows) {
        if (!r.artifact)
            continue;
        const v = JSON.parse(r.artifact);
        const row = el('div', '', 'listrow');
        row.append(el('span', r.id + ' · ' + v.records + ' records', 'grow'), btn('Preview', async () => {
            const data = await api('/artifacts/' + v.digest);
            const heading = el('h2', 'Artifact preview');
            heading.prepend(icon('output'));
            preview.replaceChildren(heading, el('strong', r.id), el('small', v.records + ' records · SHA-256 ' + v.digest));
            if (data.truncated)
                preview.append(el('small', 'Preview truncated to the permitted size.'));
            pre(preview, data.preview);
        }));
        a.append(row);
    }
}
const routes = { Home: home, Studio: studio, Automations: automations, Executions: executions, Data: artifacts, Connections: connections, Memory: memory, Settings: settingsPage };
const navItems = [{ group: 'Workspace', items: [['Home', 'Overview', 'home'], ['Studio', 'Workflow studio', 'workflow'], ['Automations', 'Automations', 'clock'], ['Executions', 'Executions', 'activity']] }, { group: 'Resources', items: [['Data', 'Data & artifacts', 'data'], ['Connections', 'Local AI', 'cpu'], ['Memory', 'Memory', 'memory']] }, { group: 'System', items: [['Settings', 'Settings', 'settings']] }];
const navButtons = new Map();
const narrow = window.matchMedia('(max-width:760px)'), tablet = window.matchMedia('(max-width:1100px)');
function navExpanded() { return narrow.matches ? document.body.classList.contains('nav-open') : tablet.matches ? document.body.classList.contains('nav-expanded') : !document.body.classList.contains('nav-collapsed'); }
function syncNav() { const expanded = navExpanded(); $('nav-toggle').setAttribute('aria-expanded', String(expanded)); $('nav-toggle').setAttribute('aria-label', expanded ? 'Collapse navigation' : 'Expand navigation'); $('nav-scrim').hidden = !narrow.matches || !expanded; $('sidebar').inert = narrow.matches && !expanded; }
function closeNav(restoreFocus = false) { document.body.classList.remove('nav-open'); syncNav(); if (restoreFocus)
    $('nav-toggle').focus(); }
function toggleNav() { if (narrow.matches)
    document.body.classList.toggle('nav-open');
else if (tablet.matches)
    document.body.classList.toggle('nav-expanded');
else
    document.body.classList.toggle('nav-collapsed'); syncNav(); if (narrow.matches && navExpanded())
    navButtons.get(page)?.focus(); }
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
        const b = btn('', () => { show(name); if (narrow.matches)
            $('main').focus(); });
        b.append(icon(symbol), el('span', label, 'nav-label'));
        b.title = label;
        b.setAttribute('aria-label', label);
        navButtons.set(name, b);
        $('nav').append(b);
    }
}
syncNav();
document.querySelector('.skip-link')?.addEventListener('click', e => { e.preventDefault(); $('main').focus(); });
function show(name) {
    if (!Object.hasOwn(routes, name))
        return;
    if (name === 'Studio' && page !== 'Studio')
        fitOnOpen = true;
    page = name;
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
    Promise.resolve().then(() => { if (page === name)
        return routes[name](); }).catch(e => { report(e); if (page === name && $('main').querySelector('.loading-view')) {
        const failed = el('div', '', 'page');
        empty(failed, 'Unable to load this view', e instanceof Error ? e.message : String(e), 'shield');
        failed.append(btn('Retry', () => show(name), 'primary'));
        $('main').replaceChildren(failed);
    } });
}
function applyTheme(name) { document.documentElement.classList.remove('light', 'macchiato', 'frappe'); const cls = { Latte: 'light', Macchiato: 'macchiato', 'Frappé': 'frappe' }; if (cls[name])
    document.documentElement.classList.add(cls[name]); document.querySelector('meta[name=theme-color]')?.setAttribute('content', getComputedStyle(document.documentElement).getPropertyValue('--crust').trim()); }
applyTheme('Mocha');
document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && narrow.matches && navExpanded()) {
        closeNav(true);
        return;
    }
    if (page !== 'Studio' || e.target.matches('input,textarea,select'))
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
let polling = false;
async function poll() {
    if (polling)
        return;
    polling = true;
    try {
        const wasBusy = status.busy;
        status = await api('/status');
        const workerBadge = document.getElementById('worker-status');
        if (workerBadge) {
            workerBadge.dataset.state = status.worker ? 'running' : 'stopped';
            workerBadge.textContent = status.worker ? 'running' : 'stopped';
        }
        $('connection').textContent = status.worker ? 'Worker active' : 'Connected';
        $('connection').className = 'status-chip good';
        updateOverview();
        if (status.active && (status.busy || wasBusy || status.active !== lastRun)) {
            const r = await api('/runs/' + status.active + '/status');
            lastRun = r.id;
            if (r.pipeline === draft.pipeline.id) {
                states = Object.fromEntries((r.nodes || []).map(n => [n.id, n.status]));
                if (page === 'Studio') {
                    for (const card of document.querySelectorAll('.node')) {
                        const s = card.querySelector('.state');
                        if (s instanceof HTMLElement) {
                            const value = own(states, card.dataset.node || '') || 'Ready';
                            s.textContent = value;
                            s.dataset.state = value.toLowerCase();
                        }
                    }
                }
            }
            message(r.status + ' · ' + r.pipeline);
        }
        if (status.error)
            message(status.error, true);
        if (status.worker_error)
            message('Automation worker: ' + status.worker_error, true);
    }
    catch (e) {
        $('connection').textContent = 'Disconnected';
        $('connection').className = 'status-chip error';
    }
    finally {
        polling = false;
    }
}
async function pollLoop() { await poll(); window.setTimeout(() => void pollLoop(), document.hidden ? 15000 : status.busy ? 750 : status.worker ? 2500 : 5000); }
void (async () => { [catalog, healthReport] = await Promise.all([api('/nodes'), api('/health')]); try {
    preferences = await api('/preferences');
    applyTheme(preferences.theme);
}
catch (e) {
    report(e);
} try {
    const saved = await api('/draft');
    revision = saved.revision;
    if (saved.draft)
        draft = saved.draft;
}
catch (e) {
    report(e);
} draftBadge(); show('Home'); void pollLoop(); })().catch(e => { report(e); $('connection').textContent = 'Disconnected'; $('connection').className = 'status-chip error'; const failed = el('div', '', 'page'); empty(failed, 'Workspace connection failed', e instanceof Error ? e.message : String(e), 'shield'); failed.append(btn('Reload Studio', () => location.reload(), 'primary')); $('main').replaceChildren(failed); });
