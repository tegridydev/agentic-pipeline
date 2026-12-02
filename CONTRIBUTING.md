# Contributing

Issues and pull requests are welcome. Keep changes focused and explain what problem they solve.

* Read the [architecture](docs/architecture.md) and [development guide](docs/development.md) and [repository map](docs/repository-map.md).
* Use a separate workspace with synthetic data when testing changes.
* Preserve the native Python and TypeScript architecture. Avoid adding dependencies unless there is a clear reason for them.
* Add regression tests for behaviour changes and keep the compiled frontend in sync with its source.
* Include the commands you ran and their results in your pull request.
* Do not commit local workspace state, downloaded models, credentials or private records.

For vulnerabilities, follow [SECURITY.md](SECURITY.md) rather than posting details in a public issue.

Prefer the existing subsystem package over adding another responsibility to a public facade. Keep shared configuration in `application.py`, command policy in `commands/runtime_gate.py`, and format-specific processing in `processing/`. Review the [repository map](docs/repository-map.md) before adding a module.

Studio changes belong in `studio/routes/` or the corresponding native TypeScript view/editor module. Keep common transport checks in `studio/handler.py` and the asset inventory explicit. See [Studio](docs/ui.md).

Before publishing a source archive, follow [publication](docs/publication.md). Do not commit generated release manifests, verification receipts, caches or workspace files.
