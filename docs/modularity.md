# Application modularity

v0.11.1 separated CLI dispatch, terminal interaction and native processor responsibilities. v0.11.2 separates Studio’s interface and HTTP routing. It does not introduce a second engine, a new journal schema, new runtime dependencies or a new frontend framework.

## Ownership

- `application.py`: shared model configuration, definition loading and diagnostics. Studio, automation and managed AI no longer depend on CLI helpers.
- `cli.py`: parsing, runtime policy, dispatch and single engine ownership. `commands/` owns arguments, standalone commands and engine-backed handlers. `runtime_gate.py` retains approval checks and their original ordering.
- `terminal.py`: compatibility facade. `terminal_ui/` contains safe display, console, startup, preflight presentation, session lifecycle and grouped feature menus. The menu mixins share the session's existing engine/manager lifecycle; they do not instantiate independent managers.
- `processors.py`: compatibility facade. `processing/` owns format discovery, input dispatch, delimited and JSON/text reading, markup, SQLite snapshots, core transformations, extended transform validation, analytics, lexical retrieval, joins and atomic output publication.

## Compatibility and behaviour

Public function and class imports are preserved. A test patch targeting a private imported `defensive_sqlite` implementation now targets `processing.transforms`, which is the actual deduplication owner. Existing CLI options, terminal ordering and graph contracts are retained. `Engine`, `Store`, provider transports, storage schema and transaction boundaries are not rewritten. The version fingerprint changes; resume interrupted executions using their original checkout.

Native processor extraction keeps canonical comparison keys, cursor reuse, bounded state, protected input readers, XML DTD rejection, SQLite authorisation, atomic export and output checks. New reader dispatch adds an async generator boundary; measure its impact instead of assuming performance is unchanged. Delegated readers are explicitly closed when the input dispatcher closes, including early cancellation or output-limit failure. Regression tests exercise all four delegated format paths.

## Reproduce acceptance

```sh
python -m pytest -q
python tools/verify.py --full
python examples/reference/runner.py --records 100000
python benchmarks/compare_checkouts.py ../agentic-pipeline-v0.11.0 --sizes 100000 --repeats 3
python benchmarks/compare_checkouts.py ../agentic-pipeline-v0.11.0 --sizes 1000000 --repeats 1
```

Run comparisons with two trusted local source checkouts, the same Python interpreter, no competing heavy work and sufficient free space. The utility executes the existing synthetic scale benchmark in each checkout serially, alternates order and keeps raw verification receipts. No source download or dependency installation occurs. These are development checks, not native runtime acceptance.

## Deferred architectural work

1. Managed runtime and provider decomposition, including download and process ownership boundaries.
2. Engine scheduling/checkpoint internals and persistence transactions, only after earlier phases are stable.
3. Live browser acceptance, reviewed frontend build and native platform verification remain separate acceptance gates.

Avoid arbitrary file-size targets: cohesive large modules are preferable to a fragmented chain of indirection. New modules should have a clear owner and tests. No automatic deployment changes are part of this iteration.

## Studio modularity (v0.11.2)

- `web_api.py` retains the public `StudioService`, `StudioServer`, `Handler` and `launch` imports. `studio/handler.py` retains Host, Origin, session, framing, body limits and security headers. `studio/server.py` owns the loopback listener and shutdown.
- `studio/router.py` contains 33 exact method/path entries plus the existing bounded route families. `routes/` owns workflow, execution, model, automation, memory, storage and system operations. `StudioService` still owns the single session, planner lock, managed runtime and workers.
- `frontend/src/` separates the application entry, transport, navigation, state, views, reusable controls and graph editor. The entry point binds navigation callbacks; compiled static module imports are acyclic.
- `frontend/styles/` assembles the original CSS byte-for-byte. Static assets remain explicitly enumerated; nested path links and missing or modified assets fail receipt checks.
- The offline browser fixture executes native module scopes through a test-only import map; the optional live mode exercises HTTP and CSP separately. See [Studio](ui.md).

The engine, persistence schema, workflow definitions and model providers are unchanged. No new mandatory dependencies or automatic deployment are introduced.
