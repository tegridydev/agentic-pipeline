import { btn, el, icon } from '../components/dom.js';
import { workspaceState } from '../core/state.js';
import { checkpoint } from './drafts.js';
import { defaults, kindColor, kindIcon } from './actions.js';
export function createLibrary(host: HTMLElement, inspect: () => void) {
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
        const grouped: Record<string, string[]> = { Sources: ['input'], Agents: ['agent'], Logic: ['merge', 'bundle', 'identity', 'join'], Validation: ['approval', 'validate'], Outputs: ['output'], Processors: workspaceState.catalog.kinds.filter(x => !['input', 'agent', 'merge', 'bundle', 'identity', 'join', 'approval', 'validate', 'output'].includes(x)) };
        for (const [label, items] of Object.entries(grouped)) {
            const matches = items.filter(x => workspaceState.catalog.kinds.includes(x) && x.replaceAll('_', ' ').includes(search.value.toLowerCase().replaceAll('_', ' ')));
            if (!matches.length)
                continue;
            kinds.append(el('div', label, 'sectionlabel'));
            for (const k of matches) {
                const b = btn(k.replaceAll('_', ' '), () => {
                    if (workspaceState.draft.pipeline.nodes.length >= 256)
                        throw Error('Workflow node limit reached');
                    checkpoint();
                    let i = 1;
                    while (workspaceState.draft.pipeline.nodes.some(n => n.id === k + '-' + i))
                        i++;
                    const id = k + '-' + i;
                    workspaceState.draft.pipeline.nodes.push({ id, kind: k, depends_on: [], config: defaults(k) });
                    workspaceState.draft.positions[id] = [(100 - workspaceState.view.x) / workspaceState.view.z, (100 - workspaceState.view.y) / workspaceState.view.z];
                    workspaceState.selected = id;
                    workspaceState.graphRefresh();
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
}
