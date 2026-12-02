import { panel, pre, screen } from '../components/forms.js';
import { btn, el, empty, icon } from '../components/dom.js';
import { api } from '../core/api.js';
export async function artifacts() {
    const p = screen('Data & artifacts', 'Browse completed immutable artifact previews.');
    const a = panel(p, 'Artifacts', 'data');
    const preview = panel(p, 'Artifact preview', 'output');
    empty(preview, 'Select an artifact', 'Preview verified content without modifying the stored artifact.', 'data');
    const rows = await api<{
        run: string;
        id: string;
        artifact: string | null;
    }[]>('/artifacts');
    if (!rows.some(r => r.artifact))
        empty(a, 'No artifacts yet', 'Completed node outputs appear here after executing a workflow.', 'data');
    for (const r of rows) {
        if (!r.artifact)
            continue;
        const v = JSON.parse(r.artifact);
        const row = el('div', '', 'listrow');
        row.append(el('span', r.id + ' · ' + v.records + ' records', 'grow'), btn('Preview', async () => {
            const data = await api<{
                preview: string;
                truncated: boolean;
            }>('/artifacts/' + v.digest);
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
