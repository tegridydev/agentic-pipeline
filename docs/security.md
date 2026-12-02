# Security and trust model

Agentic Pipeline is a single-user loopback application for a trusted private workspace, not a public service or OS sandbox. Version floors are conservative checks, not proof of vulnerability-free operation. The native policy is dated 2 December 2026. The runtime setup release rechecked published version and release metadata; live advisory API access was unavailable.

## Runtime and dependency policy

| Component | Reviewed floor or pin | Evidence/qualification |
|---|---|---|
| CPython | 3.12.16 / 3.13.18 / 3.14.10 / 3.15.2 | Upstream expedited security releases 25 October 2026; respective supported branches only |
| SQLite | 3.54.1 | Current upstream release 16 October 2026; linked library must meet policy |
| Expat | 2.11.0 | 23 November 2026 security release |
| OpenSSL | 3.5.10 / 4.0.4 / 4.1.1 | 1 December 2026 security releases; 3.0 reached upstream EOL 7 September and is no longer accepted automatically |
| uv | >=0.13.10 | Current reviewed stable release; project metadata requires it and disables interpreter downloads |
| Managed Ollama | 0.40.19 | Retained exact release and platform archive SHA-256 pins; official release page identifies the reviewed release. CERT-PL CVE-2026-103663 fixed in 0.35.0; CVE-2026-108836 affected through 0.34.1. This is not complete binary CVE clearance. |
| TypeScript | 7.0.2 (dev manifest only) | Current stable npm pin; actual compile used installed 5.8.3; no new compiler or npm dependency graph verified |
| PostgreSQL/Redis/Valkey drivers | Not bundled | Reviewed latest candidates: psycopg 3.3.9 and redis 8.2.0. User managed, not installed or security cleared |

Sources reviewed: [Python security release](https://blog.python.org/2026/10/python-3152-31410-31318-31216-31118/), [SQLite](https://www.sqlite.org/releaselog/3_54_1.html), [Expat releases](https://github.com/libexpat/libexpat/releases), [OpenSSL advisory timeline](https://www.openssl-library.org/news/timeline/), [OpenSSL 1 December advisory](https://openssl-library.org/news/secadv/20261201.txt), [OpenSSL EOL](https://mirror.openssl-library.org/post/2026-09-16-eol30/), [uv release](https://github.com/astral-sh/uv/releases/tag/0.13.10), [uv advisories](https://github.com/astral-sh/uv/security/advisories), [Ollama release](https://github.com/ollama/ollama/releases/tag/v0.40.19), [CERT-PL Ollama advisory](https://cert.pl/en/posts/2026/10/CVE-2026-103663/), [Ollama SSRF advisory](https://github.com/advisories/GHSA-fr42-jr2w-mx59), [TypeScript releases](https://github.com/microsoft/typescript/releases).

Default Python dependency list is empty; the virtual-project uv lock declares only the application. Browser runtime contains native JS/CSS/HTML and no third-party JS framework. No native inference binaries, model weights, external database packages or build dependency installations are included. An empty dependency graph is not proof of zero vulnerabilities. The dev compiler pin is not a verified npm lock. The installed uv 0.10.0 does not meet the policy; a current uv lock check remains a release gate.

## Runtime remediation and dependency checks

See [setup](setup.md) for the verified isolated Python install, preflight and registry checks. The source launcher checks the existing native policy, project manifests and source patterns before ordinary interactive launch. An outdated interpreter is not accepted just because a distribution may have backported a patch. Vendor review requires evidence for the actual linked components. The setup path downloads only the reviewed platform asset after approval; it verifies the archive and checks the new interpreter before activation. Installed files are checked against a local receipt before reuse. This detects accidental tampering, not an attacker who controls both the installation and its receipt.

## Enforced boundaries

| Boundary | Controls | Limitations |
|---|---|---|
| Local API | Literal loopback, random session bearer token, strict Host/Origin/Fetch Metadata, no proxy header trust, fixed static assets, CSP, bounded request body/concurrency, malformed/ambiguous header rejection | Local DoS, same-user malware and hostile browser extensions are not sandboxed; do not share session URL or expose ports |
| Files | Workspace-relative safe paths, credential exclusions, symlink/junction checks, atomic no-overwrite publication, private POSIX state | No universal secret scanner or Windows ACL verification; local filesystem races remain possible |
| Inference | Literal loopback for local profiles; cloud identifier rejection; explicit approval for external workflows; HTTPS/public-IP checks, DNS pinning, no redirects/proxies for inference | Runtime may relay requests; use OS network restrictions |
| Agent tools | Explicit allowlist, read-only built-ins, schema validation, bounded loops, context and request budgets | Prompt injection cannot be eliminated; tool approval is pre-agent rather than per call; trusted SDK extensions run with user privileges |
| Input formats | Strict JSON, bounded parsers, DTD-disabled XML, restricted read-only SQLite imports, inert HTML/OOXML, escaped HTML and spreadsheet formula guards | Native parser defects and downstream renderers remain relevant |
| State | Defensive SQLite, journal ownership locks, transactional checkpoints, verified immutable artifacts, indexed lookup | No authenticated integrity against same-user tampering or at-rest encryption; physical disk quotas absent |
| Managed AI | Explicit expiring approval, pinned release/manifest hashes, HTTPS host restrictions, bounded archive extraction, link/collision rejection, private process configuration, cloud disabled | Native runtime not sandboxed; registry and runtime trusted for model layers; abnormal exits may leave child processes |
| Snapshots | Trusted offline source, lengths/hashes, schema/version/integrity and artifact reference checks, collision and disk checks | Unsigned manifest; no distributed snapshot, no external data backup |

Run `python agentic.py security-check` and `python agentic.py doctor` before use. The launcher offers verified runtime remediation in an interactive terminal and blocks ordinary execution if the active native policy still fails; direct SDK users must enforce the policy independently. `audit --online` explicitly sends installed package names/versions to OSV; malformed or incomplete responses are not clean results. Offline snapshots match exact affected versions and report unresolved ranges. `sbom` emits CycloneDX inventory. No installed distribution inventory proves native libraries, OS, browser or inference servers secure.

No automatic third-party package installation or cloud fallback. The isolated interpreter download requires explicit approval and does not modify the operating system. The managed installer also enforces the runtime policy. Never bypass the security gate for personal acceptance testing. The test-only override exists for isolated development fixtures. Report defects with redacted details, never secrets or real records.

See [verification](verification.md) for actual test evidence and release gates.

## Intelligence trust model

The new domain graphs use local-only permissions, no model tools, bounded request limits and strict schemas. Source evidence and model output are untrusted. Mechanical audits check associations and literal evidence but cannot establish truth. Preparation reads explicitly selected local data; reports may retain raw evidence. Use a trusted workspace and review output before publishing. Schema transforms use an allowlisted compiler with explicit approval; translations require explicit approval before assembly. No automatic sending, merging, code execution or publishing is introduced. See [intelligence](intelligence.md).
