# Development

```text
agentic.py               single source checkout entry point
pyproject.toml, uv.lock  empty default runtime dependency graph
src/agentic_pipeline/    Python application + packaged web assets
frontend/src/            strict TypeScript modules
frontend/styles/         ordered CSS source modules
frontend/tests/          graph tests + optional offline/live browser fixture
examples/                synthetic datasets and example workflows
benchmarks/              current standalone benchmarks
tests/                  subsystem-based Python regression suites
docs/                   current technical documentation
```

The SDK is imported from `src/` (the launcher sets this path). `terminal.py` presents numbered menu actions through the same services used by the CLI and Studio. No alternative engine or TUI framework is needed. Python 3.12–3.15 are supported by the source, subject to reviewed native runtime floors. No GUI toolkit or third-party package is required for the core. The only optional Python drivers used are `psycopg` and `redis`; these are user-managed and not security-cleared. Do not introduce mandatory packages without a demonstrated requirement.

## Build and test

```sh
python -m pytest -q
python -m compileall -q src tests
# From repository root, with a reviewed TypeScript compiler:
tsc -p frontend/tsconfig.json
python tools/build_styles.py
python tools/frontend_receipt.py --write
node --test frontend/tests/*.test.mjs
python benchmarks/lean.py
python benchmarks/run.py --records 100000
```

Pytest and Node are development tools, not runtime requirements. The dev manifest pins TypeScript 7.0.2; bundled JS was compiled with available 5.8.3. A verified npm lockfile and current compiler build are still outstanding. Do not install arbitrary unreviewed dependencies just to rebuild. The included Python tests use synthetic inputs, temporary workspaces and HTTP/subprocess fixtures. No virtual display is needed. The optional `frontend/tests/browser_smoke.py` fixture requires developer-provided Playwright and Chromium, not an application runtime dependency. See [UI fixture](ui.md#optional-browser-fixture).

## Baseline conventions

Workflow contract version 2, journal schema 2 and versioned BLOB embedding encodings. New workspaces only; older incompatible journals are refused, not converted. Keep current schema validation, snapshot integrity, permissions, recovery and security floors intact. This development baseline intentionally supports fresh workspaces only. Do not add compatibility paths without a demonstrated migration requirement.

All production changes require focused tests. Keep code and compiled frontend in sync. Maintain docs by responsibility, not by release-numbered copies. Keep generated caches, environments, output, model weights and secrets outside source archives.

See [setup](setup.md) for the runtime bootstrap, native capability checks, optional online audit and maintainer lockfile and dependency review procedure. The isolated Python cache is private local state and must never be committed.

## Unified verification and packaging

See [publication](publication.md) for the source release process. After changing bundled Studio assets, explicitly regenerate the local integrity receipt with `python tools/frontend_receipt.py --write` and review the diff. This is an integrity receipt, not proof of reviewed compiler provenance. Use the verification harness for reproducibility checks.

## Module organisation

Use [repository navigation](repository-map.md) for ownership and extension paths. `templates.py` remains the public facade. `template_library/` contains classic and established advanced templates; `intelligence/` contains shared domain contracts, native graph generation, adapters, audits and reports. Run `python examples/intelligence/generate_examples.py` only when intentionally regenerating tracked sample graphs. The quick verification runner includes focused test suites.

The CLI dispatches through `commands/`; `terminal_ui/` contains the console and feature menus sharing one `Session`. `processing/` contains the format-specific readers, extended transform contracts, analytics, joins and export code. Existing imports remain available through `cli.py`, `terminal.py` and `processors.py`. See [modularity and acceptance](modularity.md).

Studio modules live in `studio/` and `frontend/src/`. Add exact HTTP routes to the registry in `studio/router.py`, retain authentication and request validation in `studio/handler.py`, and keep state ownership in `StudioService`. When adding a runtime JS module, explicitly update the fixed `REQUIRED` inventory in `asset_integrity.py` and regenerate the receipt. The server does not serve arbitrary directories or source files.
