export function applyTheme(name) {
    document.documentElement.classList.remove('light', 'macchiato', 'frappe');
    const cls = { Latte: 'light', Macchiato: 'macchiato', 'Frappé': 'frappe' };
    if (cls[name])
        document.documentElement.classList.add(cls[name]);
    document.querySelector('meta[name=theme-color]')?.setAttribute('content', getComputedStyle(document.documentElement).getPropertyValue('--crust').trim());
}
