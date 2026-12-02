# Prompt engineering and evaluation

Agentic Pipeline keeps prompts as versioned source, near the task contracts they support. The prompts are guidance, not a security boundary. Application code validates schemas, model permissions, evidence references, budgets and output destinations independently.

## Instruction architecture

- `src/agentic_pipeline/prompting.py`: shared agent envelope, data boundary, tool-use rules, repair instructions and planner constraints.
- `src/agentic_pipeline/template_library/roles.py`: reusable role definitions.
- `src/agentic_pipeline/template_library/classic.py` and `advanced.py`: task-specific objectives and decision criteria.
- `src/agentic_pipeline/intelligence/domains/`: specialist instructions, review rubrics, schemas and mechanical evidence checks.
- `examples/pipelines/`: editable workflow snapshots with the same generated objectives.

A configured objective states the task, evidence scope, decision criteria and permitted uncertainty representation. The shared runtime adds the JSON schema and tool rules. Input, memory and tool results remain data in separate messages; no source-document content is interpolated into the system instruction. A user-authored objective is trusted configuration, so imported workflows still require inspection before execution.

The schema is authoritative. If a task supports `unknown`, empty values or an empty collection, use that representation instead of guessing. Where a schema has no uncertainty representation, the model may be unable to complete the record; use explicit error or quarantine policies. Do not request hidden reasoning traces. Require concise evidence or a decision rationale only where the output contract provides a field.

## Review rubrics

The reviewer assesses the original source rather than treating a generated candidate as a fact. A pass means the reviewer found the candidate adequate, revise means a specific correctable issue, and reject means a material contradiction, fabricated evidence or unusable result. Separate connections can be configured for intelligence reviewers. They are not proof of different weights or independent errors. A mechanical quote check only establishes literal presence, not entailment, provenance authenticity or truth. Consequential output remains a human-review candidate.

## Designing effective tasks

Prefer a concise task-specific objective with explicit success criteria. For example, for a repository review, request at most three material findings, each with an exact source excerpt, failure hypothesis and a concrete verification step. Do not ask the model to invent test results or produce a finding just to fill a quota.

Use examples only when they resolve real ambiguity; keep them distinct from evaluation fixtures. Additional context and examples consume tokens on every record, particularly on small models. A longer prompt is not automatically a better prompt. Keep deterministic work outside inference, use a bounded evidence packet, and avoid repeated schema or instruction text where possible. The shared runtime preserves a stable instruction prefix, while the changing data is sent separately.

The planner proposes only a bounded local DAG; code independently validates node kinds, dependencies, schemas and paths. Its output does not execute automatically. Repair prompts request corrected JSON and do not echo arbitrary provider errors into the instruction channel.

## Evaluation procedure

1. Record exact workflow, prompt revision, model identity, sampling settings, context and inference budgets.
2. Keep labelled evaluation inputs separate from examples embedded in prompts. Include normal cases, missing evidence, ambiguous cases and injected instructions inside source fields.
3. Compare old and new prompts on the same input and provider; alternate condition order, repeat stochastic trials and record request counts, schema validity, evidence checks, task accuracy, abstention and latency.
4. For semantic tasks, use a human-labelled rubric rather than requiring identical free-form text or trusting a reviewer model as ground truth. Include false acceptance and false rejection rates. A mechanically valid candidate can still be factually wrong.
5. Reject changes that weaken tool or data boundaries or exceed configured budgets. Preserve both versions and measured results for reproducibility.

`python benchmarks/prompt_quality.py --baseline /path/to/v0.11.3-github-source.zip` compares authored specialist and reviewer prompt sizes, checks schemas and records hashes without making inference requests. Add `--workspace /path/to/workspace --model local-primary` to explicitly run paired specialist smoke evaluations on the ten bundled synthetic cases using a reviewed runtime and configured local provider. These are smoke fixtures, not a held-out accuracy benchmark. Reviewer semantic quality is not scored by this harness. `benchmarks/compare_models.py` uses the exact same message builder as engine execution for its direct and orchestrated conditions. The synthetic provider benchmark's task text is intentionally kept fixed to preserve comparability.

## Research references

- [OpenAI prompt engineering](https://developers.openai.com/api/docs/guides/prompt-engineering): versioned prompts, typed dynamic values and logical boundaries.
- [OpenAI evaluation best practices](https://developers.openai.com/api/docs/guides/evaluation-best-practices): task-specific metrics and normal, edge and adversarial examples.
- [Anthropic prompting best practices](https://docs.anthropic.com/en/docs/build-with-claude/prompt-engineering/prompt-templates-and-variables): clear instructions, examples and structured context.
- [Google Cloud prompt design](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/prompts/introduction-prompt-design): task and context separation and empirical iteration.
- [OWASP prompt injection prevention](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html): defence in depth, least privilege and untrusted outputs.
- [Judging the Judges (2025)](https://aclanthology.org/2025.ijcnlp-long.18/): evaluator position bias and limitations of model-based judging.

The guidance was reviewed on 2 December 2026. No live model improvement is claimed until measured; prompts do not prevent all injection attacks.
