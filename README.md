# Agentic Pipeline

A lightweight local framework for building and running your own data and AI pipelines.

The idea is simple. Give it some data, tell it what you want to achieve, build a workflow and let it handle the processing. You can run it whenever you need or automate the whole process.

Built with Python and TypeScript. No mandatory external runtime packages, no accounts and no cloud services required for local use.

![Agentic Pipeline desktop overview](docs/screenshots/overview.png)

## Getting started

Clone the repository and run one command.

```sh
git clone https://github.com/tegridydev/agentic-pipeline.git
cd agentic-pipeline
uv run agentic.py
```

The launcher checks your system, Python runtime, local packages and source, offers verified runtime setup if needed, and prepares your workspace. It asks before downloading anything or contacting public advisory services.

Use a supported Python 3.12 to 3.15 installation and uv 0.13.10 or later, or run `python agentic.py` directly if uv is not installed or needs updating. No Node.js or AI model is needed to get started. The browser is only needed for Studio.

## Terminal menu

```text
Agentic Pipeline  |  Main menu

  1  Open Studio in your browser
  2  Create a quick workflow
  3  Saved workflows
  4  Local AI and models
  5  Automations and schedules
  6  Results and execution history
  7  System, security and workspace
  0  Exit
```

Choose a number to get started. Use 0 to go back. For your first run, choose 2, clean the included sample dataset and inspect the result. No AI model is required. You can also import a file, describe a custom objective, install or connect a local model and schedule a saved workflow from the menu.

Studio and the automation worker stay active while their selected action is running. Press Ctrl+C to stop the selected action. When closing Studio, active work finishes before you return to the menu. Installed models can be started from Local AI without downloading them again. Keep the terminal open while your managed model is serving.

Advanced commands are available through the same script:

```sh
uv run agentic.py --help
uv run agentic.py preflight
uv run agentic.py preflight --online
```

The online check sends package names and versions to public advisory services, not your workflow data. An incomplete scan is not a clean result. See [setup and security checks](docs/setup.md) for details. Run Studio on your own computer, not through a public or forwarded browser URL. Do not bypass the security checks if setup fails.

## What you can do

* Import CSV, JSON, JSONL, text, Markdown, XML, HTML, Office documents and supported SQLite data.
* Clean, filter, deduplicate, transform and analyse data using native processing nodes.
* Describe an objective and generate a workflow, or build one yourself using the visual editor.
* Connect local AI models for extraction, classification, analysis and agent workflows.
* Use local memory, lexical search and hybrid retrieval with embeddings.
* Inspect individual node results, save workflows and recover saved drafts.
* Run workflows on an interval, daily or weekly schedule, or when files are added or modified.
* Export results and back up your local workspace.

## Workflow Studio

Build and connect nodes, configure each step, validate the workflow and run it. The engine handles execution, checkpoints and result storage.

![Agentic Pipeline desktop workflow editor](docs/screenshots/studio.png)

## Local AI

Set up a managed Ollama installation or connect an existing runtime such as LM Studio, llama.cpp, MLX LM, vLLM or SGLang. The application checks your system and provides model recommendations. Downloads require your approval.

You can use the deterministic processing tools without any AI model. Model installation needs an internet connection, but installed local models can be used offline when the inference runtime is configured accordingly.

![Agentic Pipeline desktop local AI setup](docs/screenshots/local_ai.png)

## Themes

Studio supports the Catppuccin Mocha, Macchiato, Frappé and Latte palettes. Change the theme in Settings.

![Agentic Pipeline desktop Latte theme](docs/screenshots/latte.png)

[View more desktop and mobile screenshots](docs/screenshots.md).

## Documentation

* [Architecture](docs/architecture.md)
* [Systems](docs/systems.md)
* [Configuration and SDK](docs/configuration.md)
* [Storage and memory](docs/storage.md)
* [Local AI and model setup](docs/local-ai.md)
* [Studio and design](docs/ui.md)
* [CLI reference](docs/cli.md)
* [Setup and security checks](docs/setup.md)
* [Security](docs/security.md)
* [Development](docs/development.md)
* [Testing](docs/testing.md)

## Project status

Currently in active development.

Start with sample data. Do not expose the local server publicly or bypass the security checks. For security reports, follow the [security policy](SECURITY.md).

## Licence

[MIT](LICENSE)
