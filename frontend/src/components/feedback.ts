const indicator = () => document.getElementById('message')!;
export function message(s: string, bad = false) { indicator().textContent = s; indicator().title = s; indicator().className = bad ? 'error' : ''; }
export function report(e: unknown) { message(e instanceof Error ? e.message : String(e), true); }
