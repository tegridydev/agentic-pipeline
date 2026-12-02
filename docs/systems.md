# Systems and capabilities

## Workflow Studio

Overview supports pasted text/JSON, file upload (1 MiB browser limit), workspace file or folder and artifact inputs. Deterministic presets build inspectable graphs; custom objectives become bounded agent instructions. Optional model-assisted planning proposes at most eight processing stages using a restricted schema and allowlisted node kinds. Review and validate before execution. The planner does not generate executable source code or grant permissions.

Studio supports node creation, dragging, typed top-level record connections, duplicate, undo/redo, zoom/pan and per-node configuration. A workspace-backed draft saves layout and graph with revision checking; save conflicts are surfaced. Named workflow replacement is explicit. A draft may be incomplete and is never automatically executed. Catppuccin preferences persist. Executions/Data expose status, history, artifact previews and results. Adaptive polling and adjacency-based edge updates limit redundant work. The optional offline browser fixture verifies core DOM interactions; live loopback browser acceptance and cross-platform testing remain outstanding. See [Studio UI](ui.md).

## Execution and processing

- Input formats: CSV, TSV, JSON, JSONL, text, Markdown, HTML, XML, DOCX, XLSX, read-only SQLite, directory, inline records/text and existing artifacts.
- Output formats: CSV, TSV, JSON, JSONL, text, Markdown, HTML and SQLite.
- Native transforms: normalise, deduplicate, select, rename, filter, cast, fill missing, flatten, replace text, profile, statistics, group, sort, chunk, hash, join, merge, identity, bundle, lexical and hybrid retrieval, schema validation and approval.
- DAG branching, record-count conditions, bounded concurrency and independent-branch continuation policy.
- Durable stage checkpoints, optional stateless batch checkpoints, quarantine, retry budgets, pause/cancel and explicit resume. Input/model/runtime fingerprints must match; uncertain side effects are not automatically replayed. Version fingerprints protect resume across incompatible builds.

## Agent harness

Each agent receives bounded context, instructions, selected memory and authorised tools. The harness validates final records and tool arguments/results, supports repair and retry loops, tracks budgets, and distinguishes completion, failure and cancellation. Built-in tools are read-only; custom processors, tools and providers are trusted SDK code. Memory is not automatically written by models. Multi-agent workflows are graph compositions rather than unrestricted autonomous swarms. The tiny classifier is a narrow deterministic offline ML provider, not a conversational LLM. See [configuration](configuration.md) and [local AI](local-ai.md).

## Automation

| Trigger | Semantics |
|---|---|
| Interval | Every N minutes, elapsed intervals coalesce |
| Daily | Explicit UTC time |
| Weekly | Selected weekdays, UTC (Monday=0) |
| New file | Direct child matching a glob, stable across two polls |
| Modified file | New or changed file, same stability requirement |

Existing files are baselined at creation. Folder observations are not an OS subscription or proof a producer has finished; use atomic rename for reliable delivery. Workers use exclusive ownership and commit attempts before execution. Interrupted attempts are marked uncertain and not automatically replayed; a crash may lose a trigger. Automation only allows local-only workflows with no tools or approvals. Unique output paths preserve existing output. The worker must be started explicitly after relaunch; no hidden OS service is installed.

## Scope boundary

Retain the Studio and CLI, single-user SQLite journal, local artifacts, managed Ollama, manual connections and current workflow capabilities. Distributed execution, multi-user accounts, cron/webhooks, additional managed runtimes, persistent indexed knowledge bases, general model routing and expanded plugin infrastructure are outside this baseline. See [verification](verification.md) for required acceptance gates.

## Intelligence suite

Ten new native graphs use bounded specialist and reviewer calls and mechanical audit helpers. Local preparation, candidate reporting and approval-gated transformations reuse the existing engine. This is not a persistent indexed knowledge base or distributed execution system. See [intelligence](intelligence.md).
