import { $, el, icon } from './dom.js';
import { workspaceState } from '../core/state.js';
export function field(parent: HTMLElement, label: string, value = '', type = 'text') { const wrap = el('div', '', 'field'); const l = el('label', label); const i = el('input'); i.type = type; i.value = value; i.setAttribute('aria-label', label); l.append(i); wrap.append(l); parent.append(wrap); return i; }
export function choice(parent: HTMLElement, label: string, values: string[], value = '') {
    const wrap = el('div', '', 'field');
    const l = el('label', label);
    const s = el('select');
    s.setAttribute('aria-label', label);
    for (const v of values) {
        const o = el('option', v);
        o.value = v;
        s.append(o);
    }
    if (values.includes(value))
        s.value = value;
    l.append(s);
    wrap.append(l);
    parent.append(wrap);
    return s;
}
export function area(parent: HTMLElement, label: string, value = '') { const w = el('div', '', 'field'); const l = el('label', label); const t = el('textarea'); t.value = value; t.setAttribute('aria-label', label); l.append(t); w.append(l); parent.append(w); return t; }
export function panel(parent: HTMLElement, title: string, symbol = 'layers') { const p = el('section', '', 'panel'); const heading = el('h2', title); heading.prepend(icon(symbol)); p.append(heading); parent.append(p); return p; }
export function screen(title: string, subtitle: string) { const p = el('div', '', 'page'); p.dataset.view = workspaceState.page; const heading = el('div', '', 'page-heading'); const copy = el('div'); copy.append(el('h1', title), el('div', subtitle, 'muted')); heading.append(copy); p.append(heading); $('main').replaceChildren(p); return p; }
export function pre(parent: HTMLElement, v: unknown) { const p = el('pre', typeof v === 'string' ? v : JSON.stringify(v, null, 2)); parent.append(p); return p; }
export function column(parent: HTMLElement, label: string, symbol: string) { const col = el('div', '', 'home-column'); const title = el('div', label, 'column-label'); title.prepend(icon(symbol)); col.append(title); parent.append(col); return col; }
