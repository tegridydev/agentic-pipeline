# Command line

The single entry point is `agentic.py`. Run `uv run agentic.py` in a terminal. If uv itself is outdated, `python agentic.py` remains available.

Run commands from the source checkout using `python agentic.py` or a policy-compliant `uv run --locked --offline agentic.py`. Use `--root PATH` before a subcommand. With no subcommand the launcher runs its local checks, offers the online scan and enters a simple numbered menu. Use 0 to go back or exit. Subcommands provide direct scriptable access without menu navigation.

```sh
python agentic.py --help
python agentic.py runtime-setup --plan
python agentic.py security-check
python agentic.py preflight
python agentic.py doctor
python agentic.py setup
python agentic.py gui --no-browser
python agentic.py validate examples/pipelines/clean.json
python agentic.py run examples/pipelines/clean.json --dry-run
python agentic.py run examples/pipelines/clean.json
python agentic.py builder
python agentic.py agents
python agentic.py local-test
```

Examples reference bundled datasets; run the sample from the source checkout. Outputs are published under `output/` and cannot silently overwrite files. Use a new output path when repeating runs.

| Command | Function |
|---|---|
| `models list/test/set` | Configured models, discovery/probe, explicit configuration |
| `local-ai catalogue/discover/probe/pull/benchmark` | Hardware fit, endpoint discovery, synthetic capability checks, approved pull and evaluation |
| `local-ai lm-inventory/lm-load/lm-unload` | LM Studio management |
| `managed-ai install/serve` | Approved local Ollama provisioning or offline restart |
| `runs list/inspect/events/manifest` | Execution history and provenance |
| `runs resume/pause/cancel/interrupted` | Recovery and controls |
| `runs dead-letters/export-dead-letters` | Quarantined records |
| `artifacts list/preview/lineage/orphans` | Verified results and advisory orphan candidates |
| `memory list/search/set/delete/prune` | Scoped memory |
| `cache list/prune/clear` | Cache management |
| `automations list/attempts/add/enable/disable/delete/tick/worker` | Persistent triggers |
| `storage report/reclaim` | Advisory blob/journal inventory and explicitly offline reclamation |
| `workspace backup/restore` | Offline snapshots, new destination only |
| `runtime-setup --plan/--approve-download` | Review or approve the pinned isolated Python installation |
| `preflight [--online]` | System capability, manifest, source and advisory checks |
| `audit`, `sbom` | Package/native inventory and software bill of materials |

```sh
python agentic.py runs list --limit 100 --offset 0
python agentic.py runs events RUN_ID --after 0 --limit 100
python agentic.py local-ai discover --runtime llama.cpp
python agentic.py local-ai probe local-primary --mode json
python agentic.py automations add daily-report --pipeline pipelines/report.json --mode daily --at 09:00
python agentic.py automations enable daily-report
python agentic.py automations worker
```

Use each command's `--help` for exact options. See [storage](storage.md) for snapshot commands and [local AI](local-ai.md) for model management. `audit --online` is explicitly networked and sends the installed package inventory to OSV. Do not share diagnostic secrets or session URLs.

For the automatic runtime selection and online scan scope, see [setup](setup.md).

`doctor --json` explicitly requests the default JSON diagnostic and includes bundled Studio integrity. It makes no network calls and changes no workspace files. See [Phase 1 and 2](history/phase12.md) for the separate manual verification runner.

For five additional specialised objectives, input schemas and example commands, see [workflow templates](workflow-templates.md).

## Intelligence suite

The terminal quick menu has a nested Intelligence suite catalogue. The Studio objective selector supports the same graphs. Prepare, audit and report on bounded JSONL packets using `python examples/intelligence/runner.py --help`; run the generated graphs via the normal launcher. See [intelligence](intelligence.md) for all commands and limits.
