/** UI actions registered by the application entry point, not by individual views. */
let navigate: (name: string) => void;
let renderEditor: () => void;
export function bindNavigation(showView: (name: string) => void, refresh: () => void) {
    navigate = showView;
    renderEditor = refresh;
}
export function show(name: string) {
    navigate(name);
}
export function refreshEditor() {
    renderEditor();
}
