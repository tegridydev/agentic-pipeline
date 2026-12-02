import { report } from './feedback.js';
export const $ = <T extends HTMLElement = HTMLElement>(id: string) => document.getElementById(id) as T;
export const el = <K extends keyof HTMLElementTagNameMap>(tag: K, text = '', cls = '') => { const e = document.createElement(tag); e.textContent = text; e.className = cls; return e; };
export const iconPaths: Record<string, string[]> = {
    menu: ['M4 6h16M4 12h16M4 18h16'],
    home: ['M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z'],
    workflow: ['M3 3h7v7H3zM14 14h7v7h-7zM7 10v7h7M17 14V7h-7'],
    clock: ['M12 2a10 10 0 1 0 0 20a10 10 0 1 0 0-20M12 6v6l4 2'],
    activity: ['M3 4v16h18M5 14l5-5 4 4 7-8'],
    data: ['M4 6c0-4 16-4 16 0s-16 4-16 0v12c0 4 16 4 16 0V6M4 12c0 4 16 4 16 0'],
    cpu: ['M6 6h12v12H6zM9 9h6v6H9zM9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4'],
    memory: ['M3 7h18v10H3zM6 10v4M10 10v4M14 10v4M18 10v4M6 17v3M10 17v3M14 17v3M18 17v3'],
    settings: ['M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.5 1.5M16.9 16.9l1.5 1.5M5.6 18.4l1.5-1.5M16.9 7.1l1.5-1.5M12 5a7 7 0 1 0 0 14a7 7 0 1 0 0-14M12 9a3 3 0 1 0 0 6a3 3 0 1 0 0-6'],
    shield: ['M12 3l8 3v6c0 5-4 8-8 10-4-2-8-5-8-10V6zM8 12l3 3 5-6'],
    input: ['M4 3h16v18H4zM7 12h10M13 8l4 4-4 4'],
    output: ['M4 3h16v18H4zM7 12h10M13 8l4 4-4 4'],
    spark: ['M12 2l2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z'],
    layers: ['M12 3l9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5'],
    folder: ['M3 5h7l2 3h9v12H3z'],
    play: ['M8 5l12 7-12 7z'],
    save: ['M4 3h13l3 3v15H4zM8 3v7h8V3M8 21v-7h8v7'],
    undo: ['M4 10h10a6 6 0 1 1 0 12M4 10l5-5M4 10l5 5'],
    redo: ['M20 10H10a6 6 0 1 0 0 12M20 10l-5-5M20 10l-5 5'],
    check: ['M4 12l5 5L20 6'],
    plus: ['M12 5v14M5 12h14'],
    download: ['M12 3v12M7 10l5 5 5-5M4 17v4h16v-4'],
    pause: ['M8 5v14M16 5v14'],
    stop: ['M5 5h14v14H5z'],
};
export function icon(name: string): SVGSVGElement {
    const ns = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(ns, 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    svg.classList.add('icon');
    for (const d of iconPaths[name] ?? iconPaths.layers) {
        const path = document.createElementNS(ns, 'path');
        path.setAttribute('d', d);
        svg.append(path);
    }
    return svg;
}
export const btn = (text: string, fn: () => void | Promise<void>, cls = '') => {
    const e = el('button', text, cls);
    e.type = 'button';
    // Busy state is separate from semantic disabled state set by runtime probes.
    let busy = false;
    e.onclick = () => { if (e.disabled || busy)
        return; busy = true; e.setAttribute('aria-busy', 'true'); Promise.resolve().then(fn).catch(report).finally(() => { busy = false; e.removeAttribute('aria-busy'); }); };
    return e;
};
export function withIcon(button: HTMLButtonElement, name: string) { button.prepend(icon(name)); return button; }
export function pill(text: string) { const v = el('span', text.replaceAll('_', ' '), 'pill'); v.dataset.state = text.toLowerCase(); return v; }
export function empty(parent: HTMLElement, title: string, detail: string, symbol = 'folder') { const box = el('div', '', 'empty'); const copy = el('div'); copy.append(el('strong', title), el('span', detail)); box.append(icon(symbol), copy); parent.append(box); return box; }
