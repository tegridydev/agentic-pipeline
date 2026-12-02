import { Catalog, Draft, Health, Status } from './types.js';
// Shared mutable workspace state. All views reference this single object.
export const workspaceState = {
    healthReport: (null) as Health | null,
    catalog: ({ kinds: [], objectives: [], models: [] }) as Catalog,
    draft: ({ pipeline: { id: 'workflow', nodes: [] }, positions: {} }) as Draft,
    selected: '',
    page: 'Home',
    status: ({ active: null, busy: false, error: null, worker: false, worker_error: null }) as Status,
    states: ({}) as Record<string, string>,
    historyStack: ([]) as Draft[],
    redoStack: ([]) as Draft[],
    view: { x: 35, y: 40, z: 1 },
    lastRun: (null) as string | null,
    graphRefresh: (() => { }) as () => void,
    fitOnOpen: true,
    revision: (null) as string | null,
    preferences: { theme: 'Mocha', start_managed: true },
    editCount: 0,
    savedCount: 0,
    saveTimer: (undefined) as number | undefined,
    saving: (null) as Promise<void> | null,
    saveFailed: false
};
