import { area, field, panel, pre, screen } from '../components/forms.js';
import { btn, el, empty } from '../components/dom.js';
import { api } from '../core/api.js';
export async function memory() {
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
