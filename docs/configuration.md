# Configuration reference

Strict JSON and TOML are supported. Unknown keys are rejected. A pipeline has `id`, `nodes`, optional `version` (2; defaults to 2), `local_only` (true), `cache` (false), `on_error` (`stop` or `continue`), and `limits`. Node keys: `id`, `kind`, `depends_on` (array), `config` (object), `retries` (0–5, default 0), `timeout` (seconds, default 120), and optional `when` with `node` (one of its dependencies) and `min_records` (nonnegative integer). Nodes also accept optional `input_schema`, `output_schema`, `batch_size` (0–10,000, default 0), `record_errors` (`stop` or `quarantine`), `record_retries` (0–5) and `max_failed_records` (1–100,000, default 100). Record policies require batch mode. All non-input nodes require dependencies. Output nodes are terminal. Identifiers use letters, digits, underscores, dots and hyphens and start with a letter.

| Node | Configuration |
|---|---|
| input | `path`, optional `format`: csv, tsv, json, jsonl, txt, md, html, sqlite, directory, xml, docx, xlsx. Text/CSV/JSON inputs accept optional `encoding` (utf-8, utf-8-sig, utf-16, latin-1). Directories require `include` filename patterns and optional `recursive` boolean; SQLite takes `table` (default records). |
| input (inline) | `format: inline`, exactly one of `records` array or `text` string; limited to 1 MB configuration. Stored in the run snapshot. |
| input (artifact) | `format: artifact`, `digest` of an existing completed artifact in this workspace; verified before reuse. |
| output | `path` under output/, optional `format`: csv, tsv, json, jsonl, txt, md, html, sqlite |
| normalise | `{}`: collapse whitespace in strings and top-level string fields |
| deduplicate | optional `fields` array; otherwise canonical entire record |
| select | `fields` array |
| rename | `mapping` object from old to new name |
| filter | `field`, `equals` (JSON value) |
| validate | `schema` |
| identity, merge, approval | `{}`; merge concatenates upstream records in declared dependency order |
| cast | `types` mapping field names to string/integer/number/boolean |
| fill_missing | `defaults` mapping; fills absent, null or empty-string values |
| profile | `{}`; count, field types, missing counts, numeric count/min/max/mean |
| chunk | `size` and `overlap` (characters); produces text, source record index and offset |
| hash | `{}`; SHA-256 of canonical record plus original record |
| retrieve | `query`, optional `limit` 1–100 (default 5); lexical token overlap |
| join | Two ordered dependencies; `left_key`, `right_key`, `mode` (`inner` or `left`), optional `max_right_records`. Emits `{left, right}`; right-side materialisation bounded to 16 MiB and record limit. |
| hybrid_retrieve | `model`, `query`, optional `limit`, `max_items`, `semantic_weight`, `persist_embeddings`; local embedding provider, bounded candidate ranking. See [storage](storage.md). |
| sort | `field`, optional `descending`, `max_items` (1–100,000, default 10,000) |
| group | `field`, optional `max_items`; counts canonical values |
| statistics | `field`, optional `max_items`; finite numeric mean/median/population standard deviation/min/max |
| flatten | `{}`; nested object fields use dot paths; collisions fail |
| replace_text | `field`, literal nonempty `old`, `new` |
| bundle | optional `max_items` (1–10,000, default 100); one evidence array with source digest and zero-based offset |
| agent | `model`, `objective`, `schema`, optional `tools`, `iterations` (1–20, default 4), `repairs` (0–5, default 1), `request_retries` (0–3, default 0), `memory_scope` and optional `memory_query` for local providers; optional `memory_ranked`, `redact_fields`, `approval_tools` (subset of allowed tools; gate before model call) |

The schema subset supports a single type (object, array, string, integer, number, boolean, null), enum, object properties/required/additionalProperties (boolean), array items/minItems/maxItems, string minLength/maxLength, numeric minimum/maximum/exclusiveMinimum/exclusiveMaximum, const, uniqueItems, minProperties/maxProperties. Unsupported keywords including refs, pattern, unions and combinators are rejected. It is not a full JSON Schema implementation. All records are individually validated, not a whole dataset.

Defaults: concurrency 4, provider_concurrency 1 per local endpoint; max_records 1,000,000 and max_bytes 128 MiB per artifact; timeout 600 seconds per invocation; model_requests 50 and tool_calls 50 per run; context_chars 32,000 per request; output_tokens 1,024 requested per response. Additional durable limits: `total_records` (100 million logical completed artifact records), `total_bytes` (8 GiB logical completed artifact bytes; separate export byte counter), `total_retries` (1,000) and `total_tokens` (0 disables conservative UTF-8-byte-based request reservation). These are not total physical disk, exact token accounting, cumulative active runtime or hard provider expenditure limits. Provider retry can cause additional billing; enable it explicitly.

`models.json` is an object mapping names to model configurations: `base_url`, `model`, optional `key_env`, `external`, `tools`, `structured`, `protocol` (`openai` default or `ollama`), `min_request_interval_ms` (0–60,000, default 0; applies within an engine invocation). Local endpoints must use a literal loopback address. External endpoints must use HTTPS and require pipeline `local_only: false`. Do not use an untrusted endpoint. `models test` tests discovery unless `--infer` is supplied. Native Ollama uses a root URL (no `/v1`) and supports tools and embeddings when explicitly enabled. See [local AI](local-ai.md) for the complete model profile and capability checks.

Batch mode is restricted to normalise, identity, select, rename, filter, validate, cast, fill_missing, hash, replace_text and flatten. Committed batch artifacts and dead-letter metadata are durable; upstream records may be reread/skipped during resume but committed transformations are not rerun. Each batch is also flushed at approximately 4 MiB buffered data. Only transient record errors can be automatically retried; most deterministic failures require correcting input and starting a new run.

Cache is opt-in and only caches deterministic built-in transformations; `on_error: continue` finishes independent branches and blocks failed dependencies. The default is fail-fast. Directory records have `{source, record}` envelopes; SQLite input requires a closed, checkpointed snapshot and ordinary tables.

Custom processors register with `Engine.register_processor(name, Processor(execute, validate))`. The execute callable is an async generator receiving context, an async iterator of records, and config. Validation checks config before scheduling. It is trusted in-process code with the same privileges as the user; it is not sandboxed. Provider implementations register through `Engine(..., providers={name: implementation})` and must implement the async chat protocol; injected providers are trusted code and responsible for their own egress and capability checks.

Register a trusted tool with `Engine.register_tool(name, Tool(description, input_schema, execute, output_schema))`. Tool functions receive the current record and validated arguments. All custom tools and injected providers are trusted Python code, not isolated extensions. Use `agent_template(role, model, schema)` from `agentic_pipeline.templates` to create editable configurations.

## Intelligence templates

`agentic_pipeline.templates.pipeline_template` accepts the ten intelligence workflow names. Use prepared JSONL files, local structured-output model names and JSONL destinations. The generated contracts remain version 2; independent mechanical auditing is performed with the helper, not by a new engine node. See [intelligence](intelligence.md).
