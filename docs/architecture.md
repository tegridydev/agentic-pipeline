# Architecture

## Runtime stack

- Native CPython standard library, SQLite execution journal and filesystem artifacts.
- TypeScript compiled to bundled JavaScript, HTML, CSS and SVG; no browser framework or external assets. The [Studio design system](ui.md) is shared across all eight views.
- Optional user-managed Psycopg and Redis drivers for memory/cache only.
- Native Ollama HTTP and OpenAI-compatible inference transports; models and binaries are not bundled.

```text
Browser Studio            Native CLI / SDK
       |                         |
Authenticated loopback API       |
       +------------+------------+
                    |
       Configuration / planner / validation
                    |
            Async DAG engine
        +-----------+-----------+
        |                       |
 Native processors          Agent harness
        |                       |
 Schema validation       Provider + tools
        |                       |
        +----------+------------+
                   |
      Immutable JSONL artifacts + SQLite journal
                   |
      Memory, cache and automation adapters
```

## Responsibility map

| Module | Responsibility |
|---|---|
| `agentic.py`, `cli.py`, `terminal.py` | Single launcher and stable command/terminal interfaces |
| `application.py` | Shared model configuration and workflow loading; no dependency on UI interfaces |
| `commands/`, `terminal_ui/` | Argument contracts, shared runtime gate, command dispatch, console and feature menus |
| `setup.py`, `runtime_security.py`, `audit.py` | Workspace readiness, security floor, package inventory/SBOM |
| `contracts.py`, `schemas.py` | Strict JSON/TOML data contracts and schema subset |
| `engine.py` | DAG validation, concurrency, budgets, execution, recovery |
| `processors.py`, `processing/`, `documents.py`, `json_stream.py` | Public processor facade, specialised bounded readers, transforms, analytics, joins and atomic exporters |
| `agents.py`, `providers.py`, `local_model.py` | Agent loop, tools, inference abstraction and narrow offline classifier |
| `planner.py`, `templates.py`, `workflows.py`, `editing.py` | Objective planning, trusted SDK graph operations and configuration editing |
| `storage.py`, `backends.py`, `database_adapters.py`, `retrieval.py`, `management.py` | Journal, artifact lifecycle, memory, cache, retrieval, history and lineage |
| `automation.py`, `workspace_backup.py` | Persistent trigger claims and offline snapshots |
| `local_ai.py`, `managed_ai.py`, `pipelinebench.py` | Hardware estimates, runtime discovery, managed provisioning and synthetic model evaluation |
| `security.py`, `web_api.py`, `studio/` | Filesystem/network boundaries, stable Studio facade, authenticated transport, service and explicit route registry |
| `frontend/src/`, `frontend/styles/` | Native ES modules, typed browser views, graph editor and deterministic CSS assembly |
| `src/agentic_pipeline/web/` | Runtime HTML/CSS and compiled JavaScript assets |

## Execution flow

Parse and validate a workflow (maximum 256 nodes), verify DAG dependencies, authorise external operations, fingerprint inputs/models, acquire run ownership, schedule ready nodes and commit immutable artifacts. Downstream nodes consume verified JSONL. Each completed stage retains source digests; stateless batch processors can checkpoint offsets. Output publication is atomic and no-clobber.

Most readers/processors iterate records; large JSON arrays are incrementally decoded. Deduplication uses disk-backed key storage. Sort/join/bundle/retrieval deliberately materialise bounded sets. Eligible identity/merge/approval paths reuse verified artifacts; unconstrained JSONL exports copy canonical bytes with integrity checks. No checkpoint or validation is skipped solely for speed.

SQLite commits execution state. The browser does not execute model tools or arbitrary code. Network requests run in threads behind bounded provider scheduling; cancellation is cooperative. The runtime is single-user and local, not a distributed system. See [systems](systems.md), [storage](storage.md) and [security](security.md).

## Intelligence and template library

The public `templates.py` facade delegates existing graphs to `template_library/` and new domain graphs to `intelligence/`. Classic/advanced workflow definitions and domain contracts live outside the scheduler. The intelligence helper prepares and audits native graphs without adding a second engine. See [repository map](repository-map.md) and [intelligence suite](intelligence.md).
