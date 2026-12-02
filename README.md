# Agentic Pipeline

A local workflow engine for data processing and AI. Build editable workflows, process structured data, run bounded agents and inspect results through Studio, the terminal or the Python SDK.

Built with Python, SQLite and TypeScript. Deterministic workflows require no third-party Python runtime packages, cloud account or AI model.

**Status:** Public preview (v0.11.4). Native platform, live browser, reviewed frontend build and real-model acceptance are still open. Use synthetic data first.

![Agentic Pipeline desktop overview](docs/screenshots/overview.png)

## Get started

```sh
git clone https://github.com/tegridydev/agentic-pipeline.git
cd agentic-pipeline
uv run agentic.py
```

If uv is unavailable or outdated, run `python agentic.py` with Python 3.12–3.15 (use `python3` if that is your system command). The launcher checks the reviewed Python/native library policy, offers a verified isolated runtime if needed and asks before downloads or online advisory checks. See [setup](docs/setup.md). Do not bypass the security gate for ordinary use.

On a stock distribution Python, the native security check can fail even when the core is compatible. For command-line use, first run `python agentic.py runtime-setup --plan`, then approve the reviewed isolated interpreter with `python agentic.py runtime-setup --approve-download` if needed. No production bypass is required or recommended.

Choose **Create a quick workflow** to clean sample data or build a workflow. Studio opens in your local browser. Paste the session key from the terminal into its sign-in form. Connect a local instruction-following model only if you need AI features.

```sh
python agentic.py doctor
python agentic.py run examples/pipelines/clean.json
python agentic.py --help
```

Outputs are written under `output/` without overwriting existing files. Use a new output path for repeated runs.

## What it does

- Import, transform, validate, join, filter, deduplicate and export structured data and supported documents.
- Build editable DAG workflows with native processors, bounded AI agents and local retrieval.
- Use local models through reviewed local inference connections. No automatic cloud fallback.
- Inspect execution history, immutable artifacts and lineage; resume supported interrupted work.
- Schedule saved workflows or trigger them from local files. Keep the worker active explicitly.
- Build workflows visually, through the numbered terminal menu or with the Python SDK.

## Intelligence suite

Ten native workflows use specialist and reviewer agents, typed inputs and outputs, and separate mechanical audits. Reviewers default to the same model unless a distinct connection is selected. These are functional first versions, not validated production research or commercial decision systems.

| Data integration | Software | Knowledge and research | Business | Language |
|---|---|---|---|---|
| Schema harmonisation | Repository intelligence | Knowledge graph construction | Market intelligence | Multilingual localisation |
| Entity resolution | Technical documentation | Digital archive intelligence | Business opportunity intelligence | |
| | | Research discovery | | |

Choose **Create a quick workflow → Intelligence suite** in the terminal, or select the corresponding objective in Studio. Use prepared JSONL input, a configured structured-output local model and JSONL output. The sample graphs are in `examples/pipelines/`.

```sh
# List workflows and required input fields
python examples/intelligence/runner.py list

# Run an example with a configured local-primary model
python agentic.py run examples/pipelines/knowledge-graph-construction.json

# Verify candidate output and produce a domain report
python examples/intelligence/runner.py report knowledge-graph-construction \
  examples/datasets/knowledge-graph-construction.jsonl \
  output/knowledge-graph-construction.jsonl
```

The [intelligence guide](docs/intelligence.md) covers all ten workflows, preparation adapters, sharding, evidence checks, approval steps, sample inputs and current limitations. Inference is not required for preparation or auditing. Model review is not human approval. See [prompt engineering and evaluation](docs/prompt-engineering.md) for task-specific instructions, data boundaries and evaluation methods.

## Studio

![Workflow editor](docs/screenshots/studio.png)

The interface supports Catppuccin Mocha, Macchiato, Frappé and Latte. Use Settings to change themes. See [Studio guide](docs/ui.md), [local AI](docs/local-ai.md) and [screenshots](docs/screenshots.md) (historical test-fixture renders).

## Repository layout

```text
agentic.py                       Application launcher
src/agentic_pipeline/           Core engine, runtime and services
  commands/                     Scriptable command handlers and runtime gate
  terminal_ui/                  Console, startup, session and menus
  processing/                   Readers, transforms, analytics and exports
  template_library/             Established workflow definitions and contracts
  intelligence/                 Domain contracts, campaign and audit utilities
    domains/                    Language, data, knowledge, business, software
  studio/                       Authenticated HTTP transport and domain routes
  web/                          Bundled Studio runtime assets
frontend/
  src/                          Native TypeScript modules, views and editor
  styles/                       Authored CSS in cascade order
  tests/                        Graph and browser regression tests
examples/
  pipelines/                    Editable native workflow definitions
  datasets/                     Synthetic input examples
  intelligence/                 Intelligence preparation/audit entry point
  advanced/                     Advanced workflow entry points
  reference/                    Integration workloads
benchmarks/                     Reproducible performance and inference experiments
tests/                          Regression suites
tools/                          Manual verification and packaging
docs/                           User and engineering documentation
```

See [repository navigation](docs/repository-map.md) for module ownership, execution paths and extension guidance. The CLI, terminal and processor public modules remain stable entry points; their implementations are now organised by responsibility.

## Documentation

[Documentation index](docs/README.md) · [Getting started](docs/setup.md) · [CLI](docs/cli.md) · [Workflow examples](docs/workflow-templates.md) · [Intelligence suite](docs/intelligence.md) · [Architecture](docs/architecture.md) · [Security](docs/security.md) · [Development](docs/development.md) · [Verification](docs/verification.md)

## Test and benchmark

```sh
python -m pip install -r tools/requirements-test.txt
python -m pytest -q
python tools/verify.py --full
python benchmarks/intelligence.py --cases 500
python benchmarks/scale.py --sizes 100000 1000000 --repeats 3
```

Developer tools are optional and must be installed separately. The intelligence benchmark uses deterministic mock providers and measures orchestration only. See the [performance history](docs/history/performance-baseline.md) for earlier measured workloads.

## Status and security

Studio is a private loopback application, not a hosted service or OS sandbox. Model output requires review. See [security policy](SECURITY.md), [verification](docs/verification.md) and the [acceptance checklist](docs/acceptance-checklist.md).

[Audit remediation](docs/audit-remediation.md) · [Changelog](CHANGELOG.md) · [Public source publication guide](docs/publication.md)

[MIT licence](LICENSE) · [Contributing](CONTRIBUTING.md)
