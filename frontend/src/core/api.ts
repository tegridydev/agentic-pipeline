const fragment = new URLSearchParams(location.hash.slice(1));
let token = fragment.get('session') || sessionStorage.getItem('pipeline-session') || '';
if (fragment.has('session')) {
    sessionStorage.setItem('pipeline-session', token);
    history.replaceState(null, '', location.pathname);
}
export function hasSession(): boolean { return Boolean(token); }
export function setSession(value: string): void {
    token = value;
    sessionStorage.setItem('pipeline-session', token);
}
export function clearSession(): void {
    token = '';
    sessionStorage.removeItem('pipeline-session');
}
export class InvalidSession extends Error {}
export async function api<T>(path: string, data?: unknown): Promise<T> {
    const r = await fetch('/api/v1' + path, { method: data === undefined ? 'GET' : 'POST', credentials: 'omit', cache: 'no-store', redirect: 'error', referrerPolicy: 'no-referrer', headers: { Authorization: 'Bearer ' + token, ...(data === undefined ? {} : { 'Content-Type': 'application/json' }) }, body: data === undefined ? undefined : JSON.stringify(data) });
    const v = await r.json();
    if (r.status === 401) throw new InvalidSession('Invalid or expired session key');
    if (!r.ok)
        throw new Error(v.error || 'Request failed');
    return v as T;
}
