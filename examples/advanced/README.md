# Advanced agentic workflows

Three native version-2 graphs for large collections of evidence packets. These three graphs were introduced in v0.10.4; they remain supported through the template library in v0.11.0. Import the JSON definitions into Studio or run them via the normal launcher. No extra dependencies or custom nodes. Configure an approved local structured-output model named `local-primary`, or select another configured local model during shard preparation. The same model plays different roles by default; this is not an independent-model ensemble.

## Evidence contradiction atlas

Inputs: `case_id`, `question` (a proposition), `source_a`, `source_b`. Independent agents assess each source without seeing each other's outputs. Bounded joins preserve original evidence and attach assessments. A third agent reports agreement, conflict or insufficient evidence. The audit verifies exact quotations, case IDs and consistency with the two assessments. Agreement is not truth. Sources are pre-paired, not automatically discovered or collected.

## Requirements gap analysis

Inputs: `case_id`, `requirement`, `implementation`, `tests`. Supply relevant implementation excerpts and actual test evidence or a truthful description of missing evidence. Two agents independently assess implementation and test coverage. A third consolidates the results and proposes verification steps. The audit enforces conservative coverage decisions and checks excerpts. This does not execute tests, certify compliance or change code.

## Grounded QA factory

Inputs: `case_id`, `passage`. A generator proposes one extractive question and answer. A critic reviews it against the original passage. The audit checks exact quotation and answer containment. All pass/revise/reject verdicts are retained for review; a pass is not permission to use data for training. Check semantic quality, licensing, contamination and near duplicates separately. You can edit the critic node to use another configured local model.

## Quick start

Run from the source checkout using a supported runtime and a configured local model. Replace the workflow basename for each of the three examples:

```sh
uv run agentic.py run examples/pipelines/evidence-contradiction-atlas.json
python3 examples/advanced/runner.py audit evidence-contradiction-atlas examples/datasets/evidence-contradiction-atlas.jsonl output/evidence-contradiction-atlas.jsonl
```

The output is always a candidate report, not an approved decision. Run the separate audit before use. It detects missing, duplicate or unknown IDs, inconsistent joins, fabricated excerpts and selected inconsistent verdicts; it does not establish semantic truth. Keep the exact input alongside the report. No model-generated action is executed. Exports refuse overwriting; choose new paths for repeated runs.

## Large runs

```sh
python3 examples/advanced/runner.py prepare grounded-qa-factory input/passages.jsonl --job corpus-001 --model local-primary
uv run agentic.py run output/advanced-prepared/corpus-001/shard-0001.json
python3 examples/advanced/runner.py audit grounded-qa-factory output/advanced-prepared/corpus-001/shard-0001.jsonl output/advanced/corpus-001/shard-0001.jsonl
```

Preparation validates the input schema and globally unique IDs, snapshots the input once and emits a manifest and independent shards of up to 1,000 cases. It accepts up to 100,000 cases or 128 MiB of canonical JSONL. A failed preparation without a manifest must not be used; choose a new job name. Run and audit each manifest entry independently. Preparation does not run inference. Review the model and limits before executing. Do not pass sensitive or unlicensed excerpts. Input evidence remains in local artifacts.

The first two graphs require three model requests per case normally (up to six with one schema repair per call); QA requires two (up to four). Per-run limits: 6,000 model requests, 24 hours, 1,000 records per artifact, 32 MiB per artifact, 512 MiB aggregate artifact bytes, single provider concurrency. Wide/escaped records may exceed context or join budgets earlier; fail closed and use smaller shards or shorter passages. Agent processing is sequential within a node and agents are not batch-checkpointable. Interrupted agent stages may require a fresh shard run after reviewing incomplete work. No automatic retry or external execution. A 100,000-case campaign is a preparation capacity, not a tested single engine run. Pilot real inference to estimate time and quality.

## References

- [Anthropic: Building effective agents](https://www.anthropic.com/research/building-effective-agents): prompt chaining, parallel perspectives and evaluator patterns.
- [Microsoft Research: GraphRAG dynamic community selection](https://www.microsoft.com/en-us/research/blog/graphrag-improving-global-search-via-dynamic-community-selection/): bounded evidence aggregation. These templates do not implement GraphRAG.
- [NIST: Generative AI profile](https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-generative-artificial-intelligence): provenance, evaluation and review.
- [Judging the Judges](https://aclanthology.org/2025.ijcnlp-long.18/): model reviewers can be biased; require independent checks.

## Verification

`python3 -m pytest -q tests/test_advanced_workflows.py` uses the actual engine with deterministic mock providers. The three 1,000-case runs repeat synthetic examples with unique IDs; they do not measure real inference speed or reasoning accuracy.
