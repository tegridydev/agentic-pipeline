import { $, el } from '../components/dom.js';
import { workspaceState } from '../core/state.js';
import { createToolbar } from './toolbar.js';
import { createLibrary } from './library.js';
import { createCanvas } from './canvas.js';
import { createInspector } from './inspector.js';
/** Compose one editor instance, keeping its DOM and gesture state local. */
export function studio() {
    const host = el('div', '', 'studio');
    $('main').replaceChildren(host);
    createToolbar(host, () => canvas.fit());
    createLibrary(host, () => inspect());
    const canvas = createCanvas(host, () => inspect());
    const inspect = createInspector(host);
    workspaceState.graphRefresh = canvas.render;
    canvas.render();
    inspect();
    if (workspaceState.draft.pipeline.nodes.length && (workspaceState.fitOnOpen || workspaceState.view.z === 1)) {
        canvas.fit();
        canvas.transform();
    }
    workspaceState.fitOnOpen = false;
}
