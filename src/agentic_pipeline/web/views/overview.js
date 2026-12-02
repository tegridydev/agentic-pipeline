import { btn, el, empty, icon, pill, withIcon } from '../components/dom.js';
import { show } from '../core/navigation.js';
import { workspaceState } from '../core/state.js';
import { api } from '../core/api.js';
import { area, choice, column, field, panel, screen } from '../components/forms.js';
import { message, report } from '../components/feedback.js';
import { setDraft } from '../studio/actions.js';
export const deterministic = new Set(['Clean and deduplicate', 'Profile data', 'Convert format', 'Fingerprint records', 'Audit dataset quality', 'Summarise event severity', 'Calculate latency statistics']);
export const formats = { 'JSON Lines': 'jsonl', 'JSON': 'json', 'CSV': 'csv', 'TSV': 'tsv', 'Markdown': 'md', 'Plain text': 'txt', 'HTML': 'html', 'SQLite': 'sqlite' };
export function healthSummary(parent, report) {
    const row = el('div', '', 'healthbar');
    row.append(icon('shield'), el('span', !report.ready ? 'Check workspace' : report.security_runtime?.meets_reviewed_floors === false ? 'Security update required — development mode' : 'Workspace ready', report.ready && report.security_runtime?.meets_reviewed_floors !== false ? 'good' : 'error'), el('small', `${report.platform} · ${report.architecture} · Python ${report.python}`), btn('System health', () => show('Settings')));
    parent.append(row);
}
export function metric(parent, id, label, symbol, color, destination) {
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
export function updateOverview() {
    const set = (id, value, detail) => {
        const v = document.getElementById('metric-' + id), d = document.getElementById('metric-detail-' + id);
        if (v)
            v.textContent = value;
        if (d)
            d.textContent = detail;
    };
    const models = workspaceState.catalog.models.filter(x => x !== 'tiny-classifier').length + (workspaceState.catalog.embedding_models?.length || 0);
    set('draft', String(workspaceState.draft.pipeline.nodes.length), 'Nodes in current draft');
    set('models', String(models), 'Configured inference connections');
    set('worker', workspaceState.status.worker ? 'Active' : 'Stopped', 'Automation worker');
    set('execution', workspaceState.status.busy ? 'Running' : workspaceState.status.active ? 'Recent run' : 'Idle', 'Local execution');
}
export async function home() {
    workspaceState.catalog = await api('/nodes');
    if (workspaceState.page !== 'Home')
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
    if (workspaceState.healthReport)
        healthSummary(p, workspaceState.healthReport);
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
    const folderFields = () => {
        for (const f of [patterns, recursive])
            f.closest('.field')?.classList.toggle('hidden', mode.value !== 'Workspace folder');
    };
    folderFields();
    mode.onchange = () => { folderFields(); input.value = ''; input.placeholder = mode.value === 'Workspace file' ? 'input/my-data.csv' : mode.value === 'Workspace folder' ? 'input/documents' : mode.value === 'Existing artifact' ? 'Artifact SHA-256 digest' : mode.value === 'JSON records' ? '[{"text":"Example"}]' : 'Paste your data here'; };
    file.onchange = () => {
        void (async () => {
            const f = file.files?.[0];
            if (!f)
                return;
            if (f.size > 1048576)
                throw Error('File exceeds browser import limit; use a workspace path');
            const bytes = new Uint8Array(await f.arrayBuffer());
            let raw = '';
            for (let i = 0; i < bytes.length; i += 8192)
                raw += String.fromCharCode(...bytes.subarray(i, i + 8192));
            const r = await api('/import', { name: f.name, content: btoa(raw) });
            mode.value = 'Workspace file';
            folderFields();
            input.value = r.path;
            message('File imported');
        })().catch(report);
    };
    const b = panel(form, '02 · Objective', 'spark');
    const objective = choice(b, 'What should happen?', workspaceState.catalog.objectives, 'Clean and deduplicate');
    const instruction = area(b, 'Instructions / question');
    instruction.placeholder = 'Describe the output you need';
    const model = choice(b, 'Model', workspaceState.catalog.models);
    const scope = choice(b, 'Process', ['Each record', 'Whole collection']);
    const modelHint = el('small', '');
    b.append(modelHint);
    function objectiveChanged() {
        const needsModel = !deterministic.has(objective.value);
        const classifier = objective.value === 'Classify records';
        model.closest('.field')?.classList.toggle('hidden', !needsModel);
        scope.closest('.field')?.classList.toggle('hidden', objective.value !== 'Custom objective');
        instruction.closest('.field')?.classList.toggle('hidden', deterministic.has(objective.value) || classifier || ['Triage support tickets', 'Extract meeting actions'].includes(objective.value));
        if (needsModel && !classifier && model.value === 'tiny-classifier')
            model.value = workspaceState.catalog.models.find(x => x !== 'tiny-classifier') || 'tiny-classifier';
        const templateHints = { 'Audit dataset quality': 'Object records; compares raw and normalised unique profiles. JSONL output recommended.', 'Summarise event severity': 'Records must have severity: TRACE, DEBUG, INFO, WARN, ERROR or FATAL. Up to 100,000 records.', 'Calculate latency statistics': 'Numeric, non-negative latency_ms; JSONL input recommended. Up to 100,000 records.', 'Triage support tickets': 'Records must have ticket_id and text. Review suggested classifications.', 'Extract meeting actions': 'Records must have meeting_id and text; review extracted owners and deadlines.' };
        modelHint.textContent = (templateHints[objective.value] ? templateHints[objective.value] + ' ' : '') + (!needsModel ? 'No AI model required.' : classifier ? 'The built-in offline classifier is available.' : model.value === 'tiny-classifier' ? 'Connect an instruction-following model in Connections.' : 'Uses the selected model.');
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
        const selectedModel = generate ? (workspaceState.catalog.models.find(x => x === model.value && x !== 'tiny-classifier') || workspaceState.catalog.models.find(x => x !== 'tiny-classifier') || 'tiny-classifier') : model.value;
        message(generate ? 'Requesting local model proposal…' : 'Building workflow…');
        setDraft(await api(generate ? '/generate' : '/plan', { source, objective: objective.value, destination: dest.value, model: selectedModel, instruction: instruction.value, scope: scope.value, name: name.value }));
        message('Workflow ready to review');
    }
    actions.append(withIcon(btn('Build workflow', () => build(), 'primary'), 'workflow'), btn('Draft with AI', () => {
        if (!instruction.value.trim())
            throw Error('Choose Custom objective and describe what you need');
        return build(true);
    }));
    const next = panel(outputColumn, 'Quick start', 'play');
    const hasAI = workspaceState.catalog.models.some(x => x !== 'tiny-classifier');
    next.append(el('p', hasAI ? 'Local AI connection configured. Choose an objective to start.' : 'Start with the offline sample, or set up local AI for custom objectives.', 'muted'), btn('Try sample workflow', async () => { setDraft(await api('/plan', { source: { format: 'inline', records: [{ name: '  Ada  ' }, { name: 'Ada' }, { name: 'Lin' }] }, objective: 'Clean and deduplicate', destination: 'output/sample-' + Date.now() + '.jsonl', name: 'sample' })); }), btn('Local AI setup', () => show('Connections')));
    const side = column(grid, 'Workspace activity', 'activity');
    const saved = panel(side, 'Your workflows', 'folder');
    if (workspaceState.draft.pipeline.nodes.length)
        saved.append(btn('Continue current draft', () => show('Studio'), 'primary'), el('small', workspaceState.draft.pipeline.id + ' · ' + workspaceState.draft.pipeline.nodes.length + ' nodes'));
    const definitionFile = el('input');
    definitionFile.type = 'file';
    definitionFile.accept = '.json,application/json';
    definitionFile.setAttribute('aria-label', 'Import workflow definition');
    definitionFile.onchange = () => {
        void (async () => {
            const f = definitionFile.files?.[0];
            if (!f)
                return;
            if (f.size > 1000000)
                throw Error('Workflow definition too large');
            setDraft(await api('/definitions/import', { pipeline: JSON.parse(await f.text()) }));
            message('Workflow imported');
        })().catch(report);
    };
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
