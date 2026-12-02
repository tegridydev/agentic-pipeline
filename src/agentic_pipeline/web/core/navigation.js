/** UI actions registered by the application entry point, not by individual views. */
let navigate;
let renderEditor;
export function bindNavigation(showView, refresh) {
    navigate = showView;
    renderEditor = refresh;
}
export function show(name) {
    navigate(name);
}
export function refreshEditor() {
    renderEditor();
}
