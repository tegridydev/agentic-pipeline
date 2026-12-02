// Shared mutable workspace state. All views reference this single object.
export const workspaceState = {
    healthReport: (null),
    catalog: ({ kinds: [], objectives: [], models: [] }),
    draft: ({ pipeline: { id: 'workflow', nodes: [] }, positions: {} }),
    selected: '',
    page: 'Home',
    status: ({ active: null, busy: false, error: null, worker: false, worker_error: null }),
    states: ({}),
    historyStack: ([]),
    redoStack: ([]),
    view: { x: 35, y: 40, z: 1 },
    lastRun: (null),
    graphRefresh: (() => { }),
    fitOnOpen: true,
    revision: (null),
    preferences: { theme: 'Mocha', start_managed: true },
    editCount: 0,
    savedCount: 0,
    saveTimer: (undefined),
    saving: (null),
    saveFailed: false
};
