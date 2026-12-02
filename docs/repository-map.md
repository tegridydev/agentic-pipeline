# Repository navigation

Keep one execution engine and stable public imports. New domain-specific logic belongs outside core scheduling, persistence and the browser transport. The template library, command handlers, terminal and processors are organised by responsibility. Engine scheduling and the storage format remain unchanged.

## Where to make changes

| Area | Files and responsibilities |
|---|---|
| Entry points | `agentic.py`, `cli.py`, `terminal.py`: stable launcher and public interfaces |
| Application services | `application.py`: shared model configuration, definition loading and diagnostics |
| Commands | `commands/parser.py`, `runtime_gate.py`, `system.py`, `execution.py`, `models.py`, `model_commands.py`, `state.py`, `automation.py`: command-specific dispatch and resource ownership |
| Terminal | `terminal_ui/console.py`, `checks.py`, `startup.py`, `session.py`, `workflow_menu.py`, `model_menu.py`, `operations_menu.py`: session and feature interaction |
| Execution | `engine.py`: DAG scheduling, run ownership, limits, recovery and dispatch |
| Contracts | `contracts.py`, `schemas.py`, `errors.py`: public workflow and error contracts |
| Data processing | `processors.py` facade; `processing/formats.py`, `inputs.py`, `text_input.py`, `markup.py`, `sqlite_input.py`, `transforms.py`, `validation.py`, `extended.py`, `analytics.py`, `retrieval.py`, `joins.py`, `outputs.py`; `documents.py`, `json_stream.py` |
| Models and tools | `agents.py`, `providers.py`, `local_model.py`: bounded inference and deterministic tools |
| Runtime setup | `bootstrap.py`, `runtime_security.py`, `setup.py`, `preflight.py`, `audit.py`: installation and checks |
| Local AI services | `local_ai.py`, `managed_ai.py`, `pipelinebench.py`: model setup, discovery and evaluation |
| State | `storage.py`, `storage_maintenance.py`, `backends.py`, `database_adapters.py`, `workspace_backup.py`: journals, artifacts and maintenance |
| Retrieval | `retrieval.py`, `management.py`: search, state inspection and provenance |
| Workflow editing | `templates.py`, `workflows.py`, `planner.py`, `editing.py`: public factory and graph editing |
| Classic templates | `template_library/roles.py`, `schemas.py`, `classic.py`: role prompts, typed contracts and existing graphs |
| Advanced templates | `template_library/advanced.py`, `advanced_runner.py`: the original three advanced workflows and audit helpers |
| New intelligence | `intelligence/catalog.py`, `contracts.py`, `domains/`: ten named domain contracts and native graph construction |
| Intelligence utilities | `intelligence/campaigns.py`, `adapters.py`, `mapping.py`, `reporting.py`, `cli.py`: preparation, approval-gated transforms, audit and output |
| Automation | `automation.py`: explicit trigger workers and persisted attempts |
| Studio transport | `web_api.py` facade; `studio/server.py`, `handler.py`, `assets.py`: loopback lifecycle, authentication, framing and fixed asset inventory |
| Studio routes | `studio/service.py`, `router.py`, `routes/`: shared ownership and domain request handlers |
| Studio source | `frontend/src/app.ts`, `core/`, `components/`, `views/`, `studio/`: native ES modules and editor components; `frontend/styles/`: ordered CSS; generated runtime assets under `web/` |

## Entry points and ownership

The terminal menu and Studio call the same public `pipeline_template` and `workflows.plan` APIs. Classic graphs remain in `template_library`. The intelligence catalogue generates native v2 graphs with existing input, validate, agent, join, flatten and output nodes. No second execution engine was introduced.

The three established advanced example scripts still work at their original paths. They now delegate to modules under `template_library/`. Keep those wrappers to avoid breaking scripts and examples.

## Add a command or processor

Register CLI arguments in `commands/parser.py`, keep policy in `commands/runtime_gate.py`, and add a handler to the appropriate command module. Standalone commands must not create an engine unnecessarily; engine-backed commands receive the single engine owned by `cli.dispatch`.

For processors, add bounded format or transform code to `processing/`, retain the public `processors.py` exports, and update the existing engine validation/dispatch contract only when adding a node kind. Preserve streaming, deterministic bytes and cancellation behaviour.

## Add an intelligence workflow

1. Define a strict `Spec` in the matching `intelligence/domains/` module with input/output schemas, role prompts, a mechanical audit and a synthetic fixture.
2. Register it in `intelligence/catalog.py`. Keep the existing native graph unless the domain requires a genuinely different execution contract.
3. Generate matching sample files in `examples/pipelines/` and `examples/datasets/` (the script under `examples/intelligence/` regenerates these examples).
4. Add a domain-specific derived view in `intelligence/reporting.py`, and an adapter only if one is useful.
5. Test actual engine execution, output tampering, unknown IDs, missing cases, review rejection and resource limits. Update the [intelligence guide](intelligence.md).

See [development](development.md), [security](security.md) and [verification](verification.md).
