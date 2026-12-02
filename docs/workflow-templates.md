# Five specialised workflow templates (v0.10.4)

The five additions reuse existing nodes and schema contracts. No new runtime dependency, provider, processor or permission is required. Three workflows are deterministic; the other two need a configured local instruction-following model that supports structured JSON output.

## Quick start

From the source checkout, launch `uv run agentic.py` (or `python agentic.py` with a supported runtime). Select **Create a quick workflow** in the terminal or choose an objective in Studio. Use the corresponding sample JSONL dataset in `examples/datasets/`, or import your own data. Keep the default JSONL output format for nested records.

Each example is also an editable, standalone version-2 workflow definition. Run the three offline examples without installing a model:

```sh
python agentic.py run examples/pipelines/data-quality-audit.json
python agentic.py run examples/pipelines/event-severity-summary.json
python agentic.py run examples/pipelines/latency-statistics.json
```

For the AI examples, configure a trusted local structured-output model under the name `local-primary`, or edit the agent's `model` field to an existing local model name. The examples do not download a model or call a cloud service.

```sh
python agentic.py run examples/pipelines/support-ticket-triage.json
python agentic.py run examples/pipelines/meeting-action-items.json
```

All commands respect the usual runtime security checks and workspace restrictions. Output paths are under `output/`; choose a new output path for subsequent runs because overwriting is prohibited. The same basename identifies the pipeline JSON and its sample JSONL dataset. All examples use synthetic records.

## 1. Dataset quality audit

**Objective:** Audit dataset quality

**Graph:** Input → parallel raw profile and normalise → deduplicate → cleaned profile; label both profiles → bundle → output.

**Input:** Object records (CSV, JSONL or other compatible tabular formats). No required field names. The profile node reports field types, missing values (absent/null/empty string), and numeric count, mean, minimum and maximum.

**Output:** One evidence bundle, with the raw and normalised unique profiles labelled `raw_records`/`raw_fields` and `unique_records`/`unique_fields`. Evidence items carry artifact hashes and offsets. The bundled example has four source records and three unique records after whitespace normalisation; two records have missing `team` values.

**Boundaries:** Exact whole-record deduplication only, not fuzzy matching or entity resolution. Normalisation is limited to the existing top-level whitespace transform. The original input artifact remains available. This is an audit, not an automatic mutation of the source file.

## 2. Event severity summary

**Objective:** Summarise event severity

**Graph:** Input → normalise → validate → select severity → group → sort → output.

**Input:** Object records with a case-sensitive `severity` field. Map source log levels to one of `TRACE`, `DEBUG`, `INFO`, `WARN`, `ERROR`, `FATAL` first. Surrounding whitespace is normalised. Other fields are allowed but not exported.

```json
{"severity":"ERROR","message":"Synthetic request failed"}
```

**Output:** One row per observed severity, sorted by descending count. The sample produces ERROR=3, INFO=1 and WARN=1. Unobserved levels are omitted, not zero-filled. Ties retain the existing deterministic group ordering.

**Boundaries:** Counts are not incident detection, risk ratings or evidence of an attack. This workflow does not collect logs, investigate identities or trigger alerts. The existing grouping implementation is limited to 100,000 records and 16 MiB of materialised values (or a stricter configured artifact limit). Raw log records may remain in intermediate workspace artifacts; the projection is not a redaction mechanism for stored inputs.

## 3. Latency statistics

**Objective:** Calculate latency statistics

**Graph:** Input → validate → select latency_ms → statistics → output.

**Input:** Finite non-negative numeric `latency_ms` values in milliseconds. JSONL is recommended; CSV text columns require a deliberate cast to number before validation. Missing, negative and string values fail rather than silently bias the result. Extra fields are allowed but not used in the calculation.

```json
{"latency_ms":20}
```

**Output:** Count, mean, median, population standard deviation, minimum and maximum. The sample [10, 20, 30, 40, 50] produces count=5, mean=30, median=30, min=10, max=50 and population standard deviation about 14.1421. Empty input returns count=0.

**Boundaries:** This is a bounded descriptive snapshot, not a percentile or SLO monitor. No p95/p99 is computed; do not infer tail latency from the mean. The existing statistics processor limits materialisation to 100,000 records and 16 MiB (or a stricter configured artifact limit).

## 4. Support ticket triage

**Objective:** Triage support tickets

**Graph:** Input → validate → select ticket_id/text → local agent → validate structured output → output.

**Input:** One ticket per object, with `ticket_id` (1–128 characters) and `text` (1–10,000 characters). Additional fields are not sent to the model.

```json
{"ticket_id":"T-101","text":"I cannot sign in to my account. Only my account is affected. Please help today."}
```

**Output:** Ticket ID, category (`access`, `billing`, `bug`, `feature`, `other`, `unknown`), impact (`individual`, `multiple_users`, `service_wide`, `unknown`), urgency (`low`, `normal`, `high`, `unknown`), short summary and supporting excerpt. Unknown values are explicitly permitted. The synthetic fixture classifies T-101 as access/individual/high and T-102 as billing with unknown impact and urgency.

**Boundaries:** Recommendations only. No sending messages, changing priorities, assigning tickets or closing requests. The schema checks structure and allowed values, not whether model-generated IDs, summaries and excerpts match the input. Human review is required before downstream action. Do not assume the fixture's responses are predictions from a real model.

## 5. Meeting action items

**Objective:** Extract meeting actions

**Graph:** Input → validate → select meeting_id/text → local agent → validate structured output → output.

**Input:** One meeting note per object, `meeting_id` (1–128 characters) and `text` (1–10,000 characters). Split long notes deliberately, with unique IDs if necessary. Extra fields are not sent to the model.

```json
{"meeting_id":"M-101","text":"Ada agreed to publish the release notes by Friday. Lin agreed to review the tests. No deadline was set."}
```

**Output:** Meeting ID and an array of at most five explicit actions, each containing task, owner, due_date and evidence. Missing owners or deadlines must be represented as empty strings, not invented values; deadlines are extracted verbatim, not interpreted as calendar dates. No actions is a valid empty array. The sample mock output contains two actions for M-101 and none for M-102.

**Boundaries:** The five-action cap is deliberate and not a completeness guarantee for larger meetings. Review all excerpts, IDs, owners and deadlines against the input. This template never schedules or creates tasks in another system. Schema validity is not semantic correctness.

## Security and budgets

The shipped definitions are `local_only: true`, have no agent tools, use no persistent model memory, and keep the existing execution budgets. By default there are at most 50 model requests per run, including repairs. Both AI pipelines use one agent per record, with at most one configured repair; adjust budgets deliberately after evaluating model quality and cost. Long text or responses may exceed model context or token limits. Projection restricts model inputs, not the raw artifacts retained by the execution journal. Avoid importing secrets or personal information unnecessarily; review the existing storage policy.

## Design references

- OpenRefine, [reconciling](https://openrefine.org/docs/manual/reconciling/) and [transforming data](https://openrefine.org/docs/manual/transforming): distinguish exact cleaning and reconciliation.
- OpenTelemetry, [logs data model](https://opentelemetry.io/docs/specs/otel/logs/data-model/): severity mapping; this template uses a small explicit text vocabulary rather than claiming full OpenTelemetry compatibility.
- OWASP, [Logging Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html): event severity, context, monitoring and sensitive-data considerations.
- Google SRE, [Monitoring distributed systems](https://sre.google/sre-book/monitoring-distributed-systems/) and [Monitoring](https://sre.google/workbook/monitoring/): latency as an operational metric and limitations of averages.
- Atlassian, [How impact and urgency are used to calculate priority](https://support.atlassian.com/jira-service-management-cloud/docs/how-impact-and-urgency-are-used-to-calculate-priority/): keep impact and urgency separate for review.
- Asana, [Action log template](https://asana.com/templates/action-log): capture explicit tasks, owners, deadlines and context.

These references inform the design; they do not establish compliance, interoperability or model accuracy.

## Developer verification

```sh
python -m pytest -q tests/test_specialised_templates.py tests/test_storage_http_planner.py::HTTPTests::test_specialised_template_catalogue_and_plan
```

The specialised suite verifies all five shipped graphs, equivalence to guided definitions, known deterministic results, local mock structured outputs, missing/invalid inputs, unsupported AI model selection, malformed model output, denied tool requests, model input projection and Studio's loopback catalogue/planning API. Real local model quality, native runtime acceptance and live browser acceptance require separate tests.

## Further workflows

The [intelligence suite](intelligence.md) adds ten objectives in v0.11.0; the three existing [advanced workflows](../examples/advanced/README.md) remain available. The five examples described above are unchanged.
