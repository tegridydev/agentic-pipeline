# Reference workflows

Run all ten examples against disposable workspaces (no credentials, model downloads or changes to your workspace):

```sh
python examples/reference/runner.py --records 100000
python examples/reference/runner.py --case 05_business_intelligence
```

Each directory contains a normal version 2 workflow definition and instructions. The runner generates synthetic inputs and independently computes the expected canonical JSONL bytes. It verifies published outputs and every referenced artifact. It reports an output hash, result count, execution mode and elapsed time. Inputs are not shipped as bulky generated datasets. `--records` controls the dataset engineering example, not every case.

| Example | Validation mode |
|---|---|
| Dataset engineering | CSV normalisation, deduplication and filter |
| Document intelligence | DOCX parsing and trained offline classifier |
| Research automation | Lexical retrieval and mock extraction provider |
| Security analysis | Deterministic filtering and deduplication of synthetic logs |
| Business intelligence | CSV/SQLite join and grouped counts |
| Model evaluation | Six held-out offline classifier cases |
| Small model orchestration | Mock-provider malformed JSON repair and schema validation |
| Data migration | Rename, cast, quarantine one invalid row, export |
| Durable execution | Pause after first batch, reopen engine, resume, verify no repeated input |
| Offline execution | Offline classifier under Python-level non-loopback network guard |

The mock provider is a deterministic test double, not an LLM. The offline classifier is a task-specific Naive Bayes model, not a language model. The Python audit hook guards common socket events in this test process; it does not replace OS-level network isolation. Reference scripts exercise SDK execution on synthetic data and are not proof of native runtime security. For normal user execution use the reviewed launcher and native runtime.

The fixture-backed workflows need their generated input files and, for mock cases, the test provider. The reference runner is their supported entry point. Use the existing Studio examples for real provider workflows or adapt the reference definitions to an explicitly configured local model. Do not import the mock connection into a production workspace.

[Documentation index](README.md) · [Current intelligence suite](intelligence.md) · [Verification history](verification.md)
