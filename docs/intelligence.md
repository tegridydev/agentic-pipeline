# Intelligence suite (v0.11.0)

Ten functional first versions of domain-specific agentic workflows. The existing native engine handles every inference stage. The preparation, deterministic audit and derived reports are separate local Python utilities. No new runtime dependencies or provider integrations are required.

## Quick start

Configure an approved **local structured-output instruction-following model** as `local-primary` (or choose another configured model). Run from the checkout using a reviewed native runtime. The menu and Studio expose all ten objectives; select a prepared JSONL workspace file, each-record scope and JSONL destination. The classic quick menu options retain their original numbers. The sample graphs use the sample inputs below.

```sh
python examples/intelligence/runner.py list
python agentic.py run examples/pipelines/knowledge-graph-construction.json
python examples/intelligence/runner.py audit knowledge-graph-construction \
  examples/datasets/knowledge-graph-construction.jsonl \
  output/knowledge-graph-construction.jsonl
python examples/intelligence/runner.py report knowledge-graph-construction \
  examples/datasets/knowledge-graph-construction.jsonl \
  output/knowledge-graph-construction.jsonl --save output/graph-report.json
```

A native graph validates the input, calls a domain specialist, joins original evidence and candidate by case ID, calls a separate reviewer, then exports the joined candidate report. All model outputs have bounded schemas. Agents have no tools, no external network permission and no automatic execution of model recommendations. Use an OS network boundary when genuine offline inference is required; a loopback model server can itself relay requests.

The audit validates the complete shard: expected source fields, candidate and reviewer IDs, schemas, missing or duplicate cases and domain-specific checks. Audit must occur separately after engine execution, even when launched from Studio. A model reviewer pass is not evidence of truth or permission to take action. All review statuses remain in the report. Derived views use model-reviewed `pass` candidates, which still need human review.

## Workflow catalogue

All names below correspond to both `examples/pipelines/<name>.json` and `examples/datasets/<name>.jsonl`. Every source case must include a unique non-empty `case_id`. The sample file demonstrates the complete strict input schema. Extra fields are rejected. Text passages are limited to 6,000 characters; other bounds are in the graph definition.

| ID | Workflow file basename | Input fields (in addition to case_id) | Domain output and mechanical checks |
|---|---|---|---|
| 19 | `multilingual-localisation` | resource_key, locale, segment, context, glossary | Translation, preserved key/locale, supported placeholders and markup sequence |
| 18 | `digital-archive-intelligence` | document_id, passage, original_path | Metadata catalogue, literal dates and named people/organisations, exact evidence |
| 17 | `intelligent-schema-harmonisation` | source_field, target_field, source_description, target_description | Candidate mapping, allowlisted transform, evidence in both descriptions |
| 16 | `universal-entity-resolution` | left_id, right_id, left_record, right_record, left_authority_id, right_authority_id | Match/non-match/uncertain proposals; conflicting supplied authority IDs block matches |
| 12 | `business-opportunity-intelligence` | business_id, service_profile, public_snapshot | Fit, evidence, unknowns and draft introduction; no contact eligibility assertion |
| 11 | `market-intelligence-observatory` | source_id, published_date (YYYY-MM-DD), article, sector | Event type, literal event date and company, report counts by publication month |
| 10 | `technical-documentation-factory` | path, symbol, excerpt, audience | Draft documentation section, exact source association and evidence |
| 06 | `repository-intelligence` | path, excerpt, context | Candidate findings with category, severity, evidence and verification steps |
| 03 | `knowledge-graph-construction` | document_id, passage | Literal-label graph nodes and evidence-linked assertions; both endpoints must appear in quote |
| 01 | `research-discovery-engine` | paper_id, question, passage, evidence_level, publication_status | Screening, methods, findings, limitations, themes and candidate hypotheses; retracted papers cannot be included |

## Preparation and practical use

### Localisation

```sh
python examples/intelligence/runner.py prepare-localisation input/en.json output/fr-cases.jsonl --locale fr --context 'Game UI'
python examples/intelligence/runner.py prepare multilingual-localisation output/fr-cases.jsonl --job translate-fr
```

The adapter accepts flat JSON objects of resource-key to string. Supported placeholders: simple `{name}`, `{0}`, `{{name}}`, simple printf `%s`, `%d`, `%i`, `%f`, numbered printf tokens and `%%`. Literal tags are compared verbatim and in order. Unsupported brace/angle syntax is rejected by the adapter and audit. This is not a general HTML, ICU, PO or XLIFF parser. Prepare smaller shards for large resources. After running and reviewing a complete shard, explicitly assemble a new resource file (no overwrites):

```sh
python examples/intelligence/runner.py assemble-localisation \
  output/intelligence-prepared/translate-fr/shard-0001.jsonl \
  output/intelligence/translate-fr/shard-0001.jsonl output/fr.json --approve
```

Assembly requires every candidate in that shard to have a pass review, one locale and unique resource keys. Human approval is still required. Cross-shard resource assembly, persistent translation memory and linguistic benchmark scoring are future work.

### Archive and graph

```sh
python examples/intelligence/runner.py prepare-documents input/archive output/archive-cases.jsonl --kind digital-archive-intelligence
python examples/intelligence/runner.py prepare-documents input/archive output/graph-cases.jsonl --kind knowledge-graph-construction
```

The adapter reads trusted UTF-8 text/Markdown files (512 KiB per file), creates bounded non-overlapping passages and stable IDs based on paths and content hashes. It does not mutate source documents. Archive reports preserve verbatim dates and path association. Graph reports produce literal-label nodes and assertion edges, preserving polarity and supporting quotes. No OCR, fuzzy entity identity, global graph database, chronology inference or cross-shard graph clustering is implemented.

### Schema harmonisation

Prepare paired field descriptions including types, units, examples and null rules. The model proposes `identity`, `strip`, `integer`, `decimal`, `lowercase`, or no mapping. Review the report, then create an explicit mapping file by hand. Do not pass raw AI output to the transform compiler.

Example `input/approved-mapping.json`:

```json
[
  {"source": "client", "target": "name", "operation": "strip"},
  {"source": "quantity", "target": "count", "operation": "integer"}
]
```

```sh
python examples/intelligence/runner.py apply-mapping input/records.jsonl input/approved-mapping.json output/mapped.jsonl --approve
```

The compiler accepts only the five listed transforms and rejects duplicate target fields, missing fields and lossy numeric conversions. Decimal output is an exact decimal string, not a binary float. Only mapped fields appear in output. Failure aborts publication; no automatic quarantine or unit conversion is implemented. The helper is capped at 100,000 output records / 128 MiB per invocation. Use explicitly partitioned datasets for bigger runs.

### Entity resolution

```sh
python examples/intelligence/runner.py prepare-entities input/entities.jsonl output/entity-pairs.jsonl
```

Input records: `record_id`, `name`, `authority_id` (empty if unknown), `description`. The initial in-memory blocker supports up to 20,000 records, 50 records per block and 100,000 emitted candidate pairs. It groups by normalised names or identical supplied authority IDs, deduplicates pairs and rejects oversized blocks. Candidate recall is not established. AI proposes match decisions only; no automatic merge, transitive clustering or authoritative ID verification occurs. More advanced fuzzy or disk-backed blocking is deferred.

### Repository and documentation

```sh
python examples/intelligence/runner.py prepare-repository input/repository output/repo-cases.jsonl --kind repository-intelligence
python examples/intelligence/runner.py prepare-repository input/repository output/doc-cases.jsonl --kind technical-documentation-factory
```

The adapter is Python-only. It parses trusted source statically, without importing modules or executing scripts. Repository packets preserve bounded line ranges. Documentation packets contain top-level functions/classes and decorators, with oversize definitions rejected. Generated/cache directories and hidden directories are skipped; directory links are not traversed. Explicit files are checked using existing safe input rules. Do not supply source containing secrets. Multi-language parsing, cross-module symbol resolution, generated file publishing and actual execution/testing are not implemented. Reports are draft material only.

### Business, market and research

Supply precollected, licensed public snapshots as JSONL. No crawler, registry integration, scholarly search or scraping is performed. Business reports distinguish observations from potential service fit and retain unknowns; draft messages are not sent and contact eligibility is `not_assessed`. Follow applicable consent, suppression and unsubscribe requirements before any outreach. Market reports count reports by publication month, not deduplicated market events or growth. Research reports distinguish abstracts from full-text excerpts and exclude retracted sources from included findings; publication status is supplied by the user, not independently looked up. Hypotheses are candidates, not verified novel research.

## Campaigns and large-scale execution

```sh
python examples/intelligence/runner.py prepare knowledge-graph-construction output/graph-cases.jsonl --job graph-001 --model local-primary --shard-size 250
python agentic.py run output/intelligence-prepared/graph-001/shard-0001.json
# Run all manifest entries, then:
python examples/intelligence/runner.py audit-campaign output/intelligence-prepared/graph-001/manifest.json
```

Preparation snapshots the input once, checks global IDs and schema, and writes a manifest with per-shard input and graph SHA-256 hashes. It prepares up to 100,000 cases / 128 MiB, with at most 250 records per native run. Use smaller shards for wide context or resource constraints. It does not schedule or execute campaigns. The campaign audit verifies all listed inputs, definitions, output completeness and global IDs, and reports output hashes. Manifests are local integrity receipts, not signatures. Do not edit prepared inputs or graphs after preparation. If a run fails, inspect the existing execution; use a new job or a safe recovery path, not output overwrites. Agent nodes are not batch-checkpointable; interrupted agent work may need rerunning. Reports and exports are per shard; the campaign audit aggregates counts, not global semantic graphs.

| Per-shard limit | Value |
|---|---:|
| Records | 250 |
| Normal model calls | 2 per case |
| Maximum with one schema repair per stage | 1,000 total |
| Provider concurrency | 1 |
| Artifact budget | 32 MiB per artifact, 256 MiB aggregate |
| Context characters | 64,000 |
| Output tokens per request | 2,048 |
| Workflow deadline | 24 hours |

A reviewer and specialist use separate calls but the same configured model by default. This is not independent-model consensus. Do not interpret model confidence as calibrated probability. Case packets and outputs are stored in local artifacts; use only data you are authorised to process.

## Validation and research references

Run `python -m pytest -q tests/test_intelligence.py tests/test_intelligence_adapters.py` and `python benchmarks/intelligence.py --cases 500`. The benchmark runs actual engine graphs with known synthetic mock replies. It is not a real-model quality or latency benchmark. See [verification](verification.md).

The design draws on [Diátaxis](https://diataxis.fr/), [Splink](https://github.com/moj-analytical-services/splink), [Valentine](https://github.com/delftdata/valentine), [GraphRAG](https://github.com/microsoft/graphrag), [ASReview](https://github.com/asreview/asreview), [OpenAlex](https://openalex.org/), [Crossref](https://www.crossref.org/), [Dublin Core](https://www.dublincore.org/specifications/dublin-core/), [WMT quality estimation](https://github.com/WMT-QE-Task/wmt-qe-2024-data) and [SEC EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces). None are integrated or installed by this release. Confirm dataset licences and current API terms before building adapters.
