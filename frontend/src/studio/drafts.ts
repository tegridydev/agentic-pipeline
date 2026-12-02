import { $ } from '../components/dom.js';
import { workspaceState } from '../core/state.js';
import { report } from '../components/feedback.js';
import { api } from '../core/api.js';
import { refreshEditor } from '../core/navigation.js';
export function draftBadge() { const indicator = $('draft-state'); if (indicator) {
    indicator.textContent = workspaceState.saveFailed ? 'Draft not saved' : workspaceState.saving ? 'Saving draft…' : workspaceState.editCount !== workspaceState.savedCount ? 'Unsaved draft' : workspaceState.revision ? 'Draft saved' : 'No draft';
    indicator.classList.toggle('error', workspaceState.saveFailed);
} }
export function changed() { workspaceState.editCount++; workspaceState.saveFailed = false; window.clearTimeout(workspaceState.saveTimer); workspaceState.saveTimer = window.setTimeout(() => void saveDraft().catch(report), 700); draftBadge(); }
export async function saveDraft(): Promise<void> {
    window.clearTimeout(workspaceState.saveTimer);
    if (workspaceState.saving) {
        await workspaceState.saving;
        if (workspaceState.editCount !== workspaceState.savedCount)
            return saveDraft();
        return;
    }
    if (workspaceState.editCount === workspaceState.savedCount)
        return;
    const generation = workspaceState.editCount;
    const snapshot = structuredClone(workspaceState.draft);
    workspaceState.saving = (async () => { try {
        const r = await api<{
            revision: string;
        }>('/draft', { revision: workspaceState.revision, draft: snapshot });
        workspaceState.revision = r.revision;
        workspaceState.savedCount = generation;
        workspaceState.saveFailed = false;
    }
    catch (e) {
        workspaceState.saveFailed = true;
        throw e;
    }
    finally {
        workspaceState.saving = null;
        draftBadge();
    } })();
    draftBadge();
    await workspaceState.saving;
    if (workspaceState.editCount !== workspaceState.savedCount)
        await saveDraft();
}
window.addEventListener('beforeunload', e => { if (workspaceState.editCount !== workspaceState.savedCount) {
    e.preventDefault();
    e.returnValue = '';
} });
export const clone = () => structuredClone(workspaceState.draft);
export const own = <T>(obj: Record<string, T>, key: string): T | undefined => Object.hasOwn(obj, key) ? obj[key] : undefined;
export function checkpoint() {
    workspaceState.historyStack.push(clone());
    if (workspaceState.historyStack.length > 50)
        workspaceState.historyStack.shift();
    workspaceState.redoStack = [];
    changed();
}
export function undo() {
    const p = workspaceState.historyStack.pop();
    if (p) {
        workspaceState.redoStack.push(clone());
        workspaceState.draft = p;
        workspaceState.selected = '';
        changed();
        refreshEditor();
    }
}
export function redo() {
    const p = workspaceState.redoStack.pop();
    if (p) {
        workspaceState.historyStack.push(clone());
        workspaceState.draft = p;
        workspaceState.selected = '';
        changed();
        refreshEditor();
    }
}
