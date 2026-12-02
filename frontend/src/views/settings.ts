import { choice, column, field, panel, pre, screen } from '../components/forms.js';
import { api } from '../core/api.js';
import { btn, el } from '../components/dom.js';
import { workspaceState } from '../core/state.js';
import { Health } from '../core/types.js';
import { message } from '../components/feedback.js';
import { applyTheme } from '../core/theme.js';
export async function settingsPage() {
    const p = screen('Settings', 'Choose local storage independently. Changing a backend does not migrate its data.');
    const data = await api<{
        settings: Record<string, string>;
        options: Record<string, string[]>;
        execution: string;
        artifacts: string;
    }>('/storage');
    const settingsGrid = el('div', '', 'setup-columns');
    const systemColumn = column(settingsGrid, 'Workspace health', 'shield');
    const preferenceColumn = column(settingsGrid, 'Preferences & backup', 'settings');
    p.append(settingsGrid);
    const healthPanel = panel(systemColumn, 'System health', 'shield');
    const checks = el('div');
    healthPanel.append(checks);
    async function refreshHealth() { workspaceState.healthReport = await api<Health>('/health/check'); checks.replaceChildren(); for (const c of workspaceState.healthReport.checks) {
        const row = el('div', '', 'listrow');
        row.append(el('span', c.name, 'grow'), el('small', c.detail), el('span', c.status === 'pass' ? 'Ready' : c.status === 'optional' ? 'Optional' : c.status === 'warning' ? 'Update required' : 'Needs attention', c.status === 'pass' ? 'good' : c.status === 'optional' ? 'muted' : 'error'));
        checks.append(row);
    } }
    healthPanel.append(btn('Recheck system', refreshHealth));
    await refreshHealth();
    const a = panel(systemColumn, 'Storage', 'data');
    a.append(el('div', 'Execution: ' + data.execution + ' · Artifacts: ' + data.artifacts, 'muted'));
    const controls: Record<string, HTMLSelectElement> = {};
    for (const [k, v] of Object.entries(data.options))
        controls[k] = choice(a, k, v, data.settings[k]);
    a.append(btn('Apply storage settings', async () => { await api('/storage', Object.fromEntries(Object.entries(controls).map(([k, v]) => [k, v.value]))); message('Storage settings saved; old backend data retained'); }, 'primary'));
    const backup = panel(preferenceColumn, 'Backup', 'save');
    backup.append(el('small', 'For complete local workspace snapshots, close Studio and all workers, then use the workspace backup command. The journal-only backup below remains available.'));
    pre(backup, 'uv run agentic.py workspace backup /path/new-snapshot --offline-confirm');
    const backupPath = field(backup, 'Backup path', 'output/journal.sqlite');
    backup.append(btn('Back up SQLite journal', async () => { await api('/storage/backup', { path: backupPath.value }); message('Journal backup saved; artifact files are not included'); }));
    const b = panel(preferenceColumn, 'Appearance', 'settings');
    const theme = choice(b, 'Theme', ['Mocha', 'Macchiato', 'Frappé', 'Latte'], workspaceState.preferences.theme);
    const themes = el('div', '', 'theme-options');
    const themeTiles = new Map<string, HTMLButtonElement>();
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
    const launchAI = choice(b, 'Restart previously approved managed AI on launch', ['Yes', 'No'], workspaceState.preferences.start_managed ? 'Yes' : 'No');
    b.append(btn('Save preferences', async () => { workspaceState.preferences = await api('/preferences', { theme: theme.value, start_managed: launchAI.value === 'Yes' }); applyTheme(workspaceState.preferences.theme); message('Preferences saved in workspace'); }));
    theme.onchange = syncTheme;
    preferenceColumn.insertBefore(b, backup);
    a.append(el('small', 'RAM is process-local. FTS5 requires SQLite memory. PostgreSQL and Redis/Valkey require optional drivers and a local server; live verification is pending.'));
}
