# Verification

## Current development baseline

Version 0.9.10 is a local testing release. The feature scope remains frozen. No public server, Codespaces proxy exception, automatic tunnel or remote origin allowlist has been introduced. The reviewed Python, uv, native library and Ollama requirements are unchanged. No new mandatory packages are introduced.

## Executed checks

| Check | Result |
|---|---|
| Python regression suite | 425 passed in 39.48 seconds on Linux x86_64 (415 existing and 10 new tests) |
| TypeScript graph tests | 7 passed on Node 22.16.0 |
| TypeScript compilation | Strict build passed with the available compiler 5.8.3 |
| Actual local server process | Development fixture: startup, loopback HTML, authenticated API, unauthenticated rejection and Ctrl+C shutdown passed |
| Local API regression | Remote Host, foreign Origin and spoofed proxy headers rejected; bundled favicon served |
| Shutdown regression | Worker stop signal and drain before runtime disposal passed |
| CLI and Studio workflow integration | Plain saved JSON workflow listed, validated and opened with layout; unsafe paths rejected |
| Preflight status | Partial coverage displayed accurately, individual query failures reported, failed checks retained |
| Workspace protection | Package environment and cache directories excluded from workflow paths |
| Source heuristic | 34 Python files scanned with no matching literal patterns; not a full static security assessment |
| Offline Chromium rendering fixture | Eight views, file import, graph editing, save, execution and previews, automation and memory, four themes, desktop/tablet/mobile navigation and selected overflow assertions passed; no page errors |

The browser fixture uses actual compiled frontend code and backend service methods with a synthetic workspace. It is not live browser HTTP/CSP acceptance or a penetration test. Direct HTTP tests use the actual loopback server. The existing screenshot gallery is retained from the v0.9.6 rendered fixture.

The available Python 3.13.5, SQLite 3.46.1, Expat 2.7.1 and OpenSSL 3.5.5 fail the reviewed native security policy. The ordinary preflight correctly exits 3. The smoke test used the explicit development override and synthetic data only; do not use that override for acceptance testing. uv 0.10.0 and TypeScript 5.8.3 in this environment are below the reviewed project pins. An offline npm lock resolution attempt failed with ENOTCACHED, so no unverified lockfile is included. The compiled frontend is shipped; no Node or npm is needed for ordinary use.

## Reported real environment evidence

The maintainer supplied a successful v0.9.9 Codespaces terminal log. The actual approved Python archive was downloaded, verified, extracted and activated. CPython 3.14.10, SQLite 3.54.1, Expat 2.11.0 and OpenSSL 3.5.10 passed the application checks; uv 0.13.12 was detected. Workspace initialisation and the numbered menu succeeded. This confirms the Linux x86_64 bootstrap on that environment, not all platforms or the new release's managed model installer. The reported online scan had incomplete coverage and was explicitly acknowledged. It is not vulnerability clearance.

## Remaining acceptance gates

| Area | Still required |
|---|---|
| Local setup | Normal startup, cached runtime reuse and fresh workspace on the user's computer |
| Studio | Live local browser HTTP/CSP interactions, cross browser and accessibility acceptance |
| Local AI | Real reviewed inference runtime and model installation, tool and schema probes, offline inference and acceleration |
| Persistence | Real application restart, scheduled worker, interrupted run recovery and snapshots |
| Supply chain | Fresh live advisory review, verified TypeScript lockfile and compiler, optional driver and OS security review |
| Platform testing | Windows, macOS, Linux and architecture specific behaviour |

This is a controlled development release, not a stable release or a security certification. See [testing](testing.md) for the local acceptance sequence and [security](security.md) for the trust model.
