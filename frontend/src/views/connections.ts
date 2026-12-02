import { choice, column, field, panel, pre, screen } from '../components/forms.js';
import { api } from '../core/api.js';
import { btn, el } from '../components/dom.js';
import { workspaceState } from '../core/state.js';
import { message, report } from '../components/feedback.js';
export interface RuntimePreset {
    id: string;
    url: string;
    protocol: string;
    instructions: string;
    source: string;
}
export interface ModelCard {
    tag: string;
    download_gb_estimate: number;
    minimum_ram_gib_estimate: number;
    role: string;
    licence: string;
    temperature: number | null;
    top_p: number | null;
    fit: string;
    pull_command: string;
    source: string;
}
export interface AISetup {
    hardware: {
        os: string;
        architecture: string;
        ram_bytes: number | null;
        available_ram_bytes: number | null;
        workspace_free_bytes: number | null;
        note: string;
    };
    models: ModelCard[];
    runtimes: RuntimePreset[];
    review_date: string;
}
export const gib = (bytes: number | null) => bytes === null ? 'Unknown' : (bytes / 1024 ** 3).toFixed(1) + ' GiB';
export async function connections() {
    const p = screen('Local AI setup', 'Install a managed model or connect an existing runtime. No account or automatic cloud fallback.');
    const info = await api<AISetup>('/local-ai');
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
    type ManagedStatus = {
        phase: string;
        busy: boolean;
        running: boolean;
        installed: boolean;
        platform_supported: boolean;
        platform_note?: string;
        error: string | null;
        completed: number;
        total: number | null;
        connection?: string;
        tools_verified?: boolean;
    };
    type InstallPlan = {
        id: string;
        asset: string;
        runtime_version: string;
        runtime_digest: string;
        tag: string;
        model_digest: string;
        model_bytes: number;
        required_free_bytes: number;
        connection: string;
        licence: string;
        source: string;
        runtime_source: string;
    };
    const prepare = btn('Prepare installation', async () => {
        if (!confirm('Connect to the official model registry to resolve the selected model manifest? No runtime or model weights will be downloaded yet.'))
            return;
        review.replaceChildren(el('small', 'Resolving model metadata…'));
        const plan = await api<InstallPlan>('/managed-ai/plan', { tag: pick.value, online_ack: true });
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
        const state = await api<ManagedStatus>('/managed-ai/status');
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
            workspaceState.catalog = await api('/nodes');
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
    runtime.onchange = () => { const r = info.runtimes.find(x => x.id === runtime.value)!; address.value = r.url; instructions.textContent = r.instructions; results.replaceChildren(); };
    const results = el('div', '', 'setup-results');
    const model = field(step, 'Installed model identifier', '');
    step.append(btn('Find installed models', async () => { results.replaceChildren(el('small', 'Checking the selected local endpoint…')); const data = await api<{
        models: string[];
        note: string;
    }>('/local-ai/probe', { runtime: runtime.value, url: address.value, key_env: key.value }); results.replaceChildren(el('small', data.note)); for (const id of data.models) {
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
        throw Error('Select LM Studio first'); const inventory = await api<{
        key: string;
        type: string;
        loaded: boolean;
    }[]>('/local-ai/lm-inventory', { url: address.value, key_env: key.value }); lmResults.replaceChildren(); for (const item of inventory) {
        const row = el('div', '', 'listrow');
        row.append(el('span', item.key, 'grow'), el('small', item.loaded ? 'Loaded' : 'Installed'), btn('Load', async () => { if (!confirm('Load this installed model with an 8K context?'))
            return; const response = await api<{
            instance_id: string;
        }>('/local-ai/lm-load', { url: address.value, key_env: key.value, model: item.key, context: 8192, approved: true }); model.value = response.instance_id; message('Model loaded'); }));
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
    final.append(btn('Save connection', async () => { const native = runtime.value === 'ollama'; const embed = purpose.value === 'Embeddings'; await api('/local-ai/connect', { runtime: runtime.value, model: model.value, name: name.value, offline_ack: check.checked, options: { url: address.value, key_env: key.value, structured: !embed && structured.value === 'Yes', tools: !embed && tools.value === 'Yes', embeddings: embed, temperature: temp.value === '' ? null : Number(temp.value), top_p: top.value === '' ? null : Number(top.value), context_tokens: native ? Number(context.value) : 0, thinking: native && thinking.value !== 'Model default' ? thinking.value === 'On' : null, keep_alive_seconds: native && residency.value !== 'Server default' ? (residency.value === 'Unload after request' ? 0 : 300) : null, expected_digest: native ? digest.value : '', require_local_model: native, timeout_seconds: Number(timeout.value) } }); workspaceState.catalog = await api('/nodes'); message('Connection saved. Run a synthetic capability test below.'); await connections(); }, 'primary'));
    const configured = panel(managedColumn, 'Configured models', 'layers');
    for (const n of (await api<{
        names: string[];
    }>('/models')).names) {
        const row = el('div', '', 'listrow');
        row.append(el('span', n, 'grow'));
        if (n !== 'tiny-classifier') {
            for (const mode of ['json', 'tool', 'embedding'])
                row.append(btn('Test ' + mode, async () => { const result = await api<{
                    passed: boolean;
                    mode: string;
                }>('/local-ai/test', { name: n, mode }); message(result.passed ? 'Passed ' + mode + ' probe' : 'Failed ' + mode + ' probe', !result.passed); }));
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
        return; await api('/models', { name: nm.value, config: { base_url: u.value, model: md.value, protocol: protocol.value, key_env: ky.value, external: external.value === 'Yes', structured: struct.value === 'Yes', tools: tool.value === 'Yes' } }); workspaceState.catalog = await api('/nodes'); message('Connection saved'); await connections(); }));
    p.append(manual);
}
