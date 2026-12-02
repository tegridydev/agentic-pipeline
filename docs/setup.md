# Setup and security checks

## Quick start

Run `uv run agentic.py` from the repository, or `python agentic.py` if uv is unavailable or below the reviewed floor. A supported Python bootstrap interpreter (3.12 to 3.15), a trusted checkout and a web browser are needed. The core does not require uv, pip, Node.js or an AI model. If the active interpreter meets the reviewed native library policy, the launcher performs local preflight, offers the optional live audit, initialises the workspace and opens the numbered menu. If it does not, the interactive launcher offers a reviewed isolated Python install. The user must approve the download. Existing workspace data is not modified by the installer.

For noninteractive setup:

```sh
python agentic.py runtime-setup --plan
python agentic.py runtime-setup --approve-download
python agentic.py security-check
python agentic.py preflight
python agentic.py gui --no-browser
```

The plan prints the exact source URL, SHA256, platform and location. The reviewed runtime is CPython 3.14.10 from the immutable Astral `20261201` release. That release updated OpenSSL to 3.5.10. The actual linked versions and SQLite JSON index and defensive configuration capabilities are checked after extraction and again before reuse. An older or unsuitable build is not activated.

The platform selection covers Linux glibc x86_64 and ARM64, macOS Intel and Apple Silicon, and Windows x86_64 and ARM64. Actual installation on all six targets is still an acceptance gate. Linux musl and other targets require a separately reviewed interpreter. The source includes published SHA256 values from the official release asset listing. The archive must match the exact digest, and extraction uses bounded sizes, counts and Python's `data` filter. In-tree relative links are allowed; escaping links and special files are rejected. Allow at least 1.2 GiB of free disk space. No downloaded shell script, administrator privileges, driver changes or global Python installation are used.

The cache lives under `.agentic-runtime/` in the checkout, outside normal workflow ingestion and ignored by Git. It is not included in workspace snapshots. The original OS Python stays installed. The source launcher checks the local receipt and all payload files and links before selecting a cached interpreter. A Python child is launched in isolated mode with bytecode writes disabled. Keep that installation unmodified; optional drivers should be installed in a separately reviewed user environment, not injected into the managed payload. If an installation is corrupt, stop the app, remove the affected digest directory from `.agentic-runtime/` and explicitly approve a new install. Do not delete your workspace. The receipt is local integrity metadata, not publisher attestation or protection against malicious modification by the same OS user.

Once installed and verified, the runtime reuse path needs no network access. Direct SDK imports and invocations with explicit argv do not switch interpreters. An existing `uv` installation is optional. Old uv versions may refuse to run the project before Python starts; use direct Python for remediation. `uv --offline` applies to uv itself, not explicitly approved application downloads. Never bypass the runtime policy for normal use.

## Runtime probe failures

If setup downloads the approved archive but rejects the extracted interpreter, the launcher now prints each failing native component with its detected version and required floor. SQLite capability failures include the actual diagnostic. A failed child process reports its exit status and bounded, sanitised diagnostic output. The installation is not activated if any check fails.

Version 0.9.9 corrects the OpenSSL version comparison. CPython exposes the OpenSSL 3 release `3.5.10` as `(3, 5, 0, 10, 0)`, not `(3, 5, 10, 0, 0)`. The policy now normalises the five fields and checks agreement with the linked library release string. The required versions and approved archive digests are unchanged. Older or unknown builds and prereleases remain rejected.

After updating the source, rerun `uv run agentic.py` and approve the reviewed download if requested. A failed staged installation is removed automatically; a retry may need to download the archive again. There is no need to remove `.venv`, reinstall uv or disable security checks. After a successful installation, `uv run agentic.py security-check` reports the active managed interpreter. If a different check fails, retain the full diagnostic and do not bypass the policy.

See [CPython SSL documentation](https://docs.python.org/3.14/library/ssl.html) and the [reviewed runtime build manifest](https://github.com/astral-sh/python-build-standalone/blob/20261201/pythonbuild/downloads.json).

## Local machine testing

Studio listens only on `127.0.0.1` and requires the exact localhost Host, an authenticated session and matching Origin for mutations. Open the loopback URL printed by the launcher on the same computer and paste the separately printed session key into the sign-in form. If automatic browser opening fails, choose the local URL option or run `python agentic.py gui --no-browser`. Keep the terminal open and do not share the session token.

Codespaces can be used for terminal and engine testing, but its forwarded HTTPS hostname is intentionally not supported by Studio. No public binding, proxy header trust, remote origin exception or automatic tunnel is provided. Use a local computer for browser acceptance. Vendor backports do not automatically satisfy the upstream native policy.

## Built in security checks

| Command | What it checks |
|---|---|
| `security-check` | Active interpreter and reviewed CPython, SQLite, Expat and TLS floors |
| `doctor` | OS, architecture, disk, SQLite capabilities, FTS5, configuration, workspace paths and runtime availability |
| `preflight` | Doctor, native security policy, project manifests and lock metadata, installed Python distributions, uv version and a small Python AST pattern scan |
| `preflight --online` | Adds OSV queries for installed PyPI packages, optional candidate versions and declared or locked npm dependencies; compares public project pins with official registry and GitHub release metadata |
| `audit --online` | Existing installed Python distribution advisory scan |
| `sbom` | CycloneDX inventory of the observed Python environment |

The normal launcher automatically checks native policy, project manifests, package inventory, source patterns and workspace readiness. If the user approves a live scan, known findings block the interactive session. Incomplete coverage requires a separate decision to continue with local checks only. A declined scan is explicitly reported as unqueried. The workspace is initialised only after the startup checks and decisions. The terminal menu provides a repeat scan action. Online checks are explicitly requested and never execute package code. They send package names and versions to public services and request public release metadata. No workflow content, prompts or model data are sent by these checks. A failed query, malformed or paginated response, missing lock or unknown native build must not be treated as a clean audit. The CLI returns a nonzero status for incomplete online coverage or detected vulnerabilities. The terminal displays PARTIAL for incomplete coverage and lists the missing dependency graph or unavailable query. It does not repeat successful local checks after the online scan. The offline preflight may pass when only development dependency resolution is outstanding; it does not claim a live audit.

The default runtime still has no mandatory PyPI or JavaScript dependencies. TypeScript 7.0.2 is a development pin. Psycopg 3.3.9 and Redis 8.2.0 are the candidates recorded in the review dated 2 December 2026; they are optional, not bundled, installed or security cleared. No verified npm lockfile could be resolved in this environment. The online report therefore marks transitive npm coverage incomplete until a maintainer generates and verifies the lock. Version differences mean review is needed, not that a package is necessarily vulnerable or that the newest release should be installed blindly.

## Maintainer release checks

Use maintained tools in addition to our narrow built in check. Do not install scanners into the application's default environment. Review and verify the scanner itself before use.

1. On a reviewed recent uv installation, run `uv lock --check --offline` and `uv audit --frozen`. The newer uv audit checks known advisories and adverse package statuses. Scan the actual environment with a separately reviewed `pip-audit` installation if needed.
2. Generate the frontend lock in a connected development environment using `cd frontend` then `npm install --package-lock-only --ignore-scripts`. Inspect and commit `package-lock.json` only after reviewing the resolved packages and integrity hashes. Run `npm audit --package-lock-only`, `npm ci --ignore-scripts` and the frontend build/tests with the reviewed compiler. Never apply `npm audit fix --force` blindly.
3. Use a reviewed OSV Scanner build on the dependency lockfiles (`osv-scanner scan source -r .`). Enable GitHub dependency graph, Dependabot alerts, security updates and secret scanning where available. The weekly Dependabot configuration in this repository proposes changes for review; it does not auto merge them.
4. Check vendor advisories and actual OS package revisions for system libraries. Use a maintained OS or container scanner appropriate to the distro, and separately review browser, libpq, GPU and local inference runtime versions. A Python package scan cannot certify those components.
5. Run a maintained static analysis tool and credential scan independently, then the full regression suite. Our AST check is only a small heuristic, not complete SAST or penetration testing. Verify downloaded releases using publisher provenance where available. GitHub's `gh release verify-asset` can independently verify immutable release asset attestations.

## References reviewed 2 December 2026

* [Astral Python standalone 20261201 release](https://github.com/astral-sh/python-build-standalone/releases/tag/20261201) and [official archive digests](https://github.com/astral-sh/python-build-standalone/releases/expanded_assets/20261201)
* [uv vulnerability and malware checks](https://astral.sh/blog/uv-audit), [uv CLI documentation](https://docs.astral.sh/uv/reference/cli/) and [uv 0.13.10 release](https://github.com/astral-sh/uv/releases/tag/0.13.10)
* [PyPA pip-audit](https://github.com/pypa/pip-audit) and [OSV Scanner supported lockfiles](https://google.github.io/osv-scanner/supported-languages-and-lockfiles/)
* [Psycopg PyPI](https://pypi.org/project/psycopg/), [Redis PyPI](https://pypi.org/project/redis/), [TypeScript npm](https://www.npmjs.com/package/typescript), [Ollama release](https://github.com/ollama/ollama/releases/tag/v0.40.19)
* [Ubuntu OpenSSL security notice](https://ubuntu.com/security/notices/USN-8625-1) (example of vendor backports, not clearance of a specific Codespace)
* [GitHub immutable release verification](https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/secure-your-dependencies/verify-release-integrity), [Dependabot configuration](https://docs.github.com/en/code-security/how-tos/secure-your-supply-chain/secure-your-dependencies/configure-version-updates)

No scan proves that software has no vulnerabilities. Maintain a current advisory review and run the acceptance checks before processing sensitive data.

## Intelligence suite

The ten new workflows use existing local model setup and the same native runtime security gate. Preparation and audit are separate manual utilities. No extra runtime package is required. See [intelligence](intelligence.md).
