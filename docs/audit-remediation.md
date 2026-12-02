# Audit remediation (0.11.4)

The independent audit of 0.11.2 was reconciled against 0.11.3. This release retains the local-first runtime, journal schema and existing permission model. Stop all older processes before upgrading; lock namespaces and the engine fingerprint changed. Resume older interrupted executions using their original checkout.

## Findings and behaviour

| Finding | Remediation and limitation |
|---|---|
| CSV signs and ordering | Spreadsheet mode preserves unambiguous ASCII signed numeric strings and lone signs; potential expressions still receive an apostrophe. Direct CSV/TSV conversions preserve source header order. Explicit `columns` governs other exports. `csv_mode: lossless` preserves formula-looking strings, which are unsafe to open in spreadsheets. Never select it for untrusted spreadsheet imports. CSV quoting, null/empty and type distinctions are not byte-lossless. |
| Sparse CSV | Bounded disk spool discovers the union of columns; missing/null fields become blank. Explicit columns reject unexpected fields. |
| Join key mismatch | Default exact typing is unchanged. Zero matches emit `join.no_matches` with observed key types. `key_type: string` or `integer` opts into restricted coercion; `require_matches: true` fails if no match. |
| Office data | Workbook order and sheet names are exposed; formulas and cached values are inert metadata, never evaluated. Word tabs and line breaks are retained. Only supported OOXML components are parsed; no external references. |
| Invalid records | `on_invalid_record: quarantine` on CSV/TSV/JSONL input nodes permits safely framed malformed rows or invalid JSON lines to enter the dead-letter journal; default remains stop. CSV field budget is up to 8 MiB within input limits. Invalid framing, invalid encoding and exhausted global budgets still fail closed. SQLite BLOBs use a tagged Base64 object. Escaped lone Unicode surrogates are rejected before publication. Known static errors are safely surfaced; arbitrary exceptions and provider bodies remain redacted. |
| Nonportable paths | Colon, backslash and Windows reserved components remain deliberately forbidden. The diagnostic now states the real restriction. Rename such files before directory processing or workspace backup; no unsafe path fallback. |
| Runtime gate | Quickstart documents the explicit managed-runtime plan/approval; interactive command-line calls offer installation. Floors are minimums on reviewed branches, not exact patch pins. The report warns when the review is older than 30 days. Vendor backports require independently reviewed build evidence, not automatic acceptance. Linux managed Ollama installation needs Python 3.14+ for Zstandard; external local connections and core remain supported on compatible 3.12+. |
| Agents | Local-only, tool-free, stateless agents can opt into `batch_size`, `record_errors: quarantine` and record retries. Committed batches are durable; uncommitted inference can repeat, not exactly once. Trusted injected providers cannot resume. `record_concurrency` 1–32 provides ordered bounded execution for uncheckpointed stateless local agents, further constrained by `limits.provider_concurrency`. These modes cannot be combined in this version. `cache_records: true` with pipeline `cache: true` requires a native local Ollama digest pin, no injected provider, no tools/memory and local SQLite cache; model identity and result schemas are checked, individual entries capped at 64 KiB. Cached outputs replay earlier stochastic results rather than making inference deterministic. |
| Reviewer | `--reviewer-model` selects a separate connection for intelligence campaigns. Same-model review is labelled accordingly. A distinct connection is not proof of an independent model. Consequential evidence checks require at least 12 characters after trimming outer whitespace and a literal source substring; still not semantic entailment. Human review remains mandatory. |
| Provider | Absolute HTTP deadlines, active socket cancellation, bounded worker threads and DNS pinning. A blocked OS DNS resolver may persist in a bounded daemon worker until the OS returns. Loopback checks do not prove the server never proxies to cloud. Native model identity checks and managed no-cloud configuration help; enforce OS egress restrictions for high assurance. |
| Durability | POSIX parent directory fsync where supported; exclusive file publication uses hardlink or exclusive native rename without replacement. Linux fallback tested; actual FAT/exFAT, Windows, macOS and power-loss behaviour still need platform validation. Unsupported platforms fail closed. `storage reclaim-temporary` explicitly removes old recognised private blob/dedup scratch files with offline confirmation. Unknown and output scratch files are excluded. |
| Automations | Fresh dispatch time for each job, SHA-256 lock namespaces and per-job unexpected failure reporting. Studio exposes a worker failure rather than silently losing it. Fatal journal errors remain fail-stop. |
| Studio | Separate session key no longer passed via browser launcher argv, header deadline, 32 connection slots and explicit overload response. Local denial of service is still possible. CSP removes unsafe-inline style source; real-browser enforcement remains an acceptance gate. |
| SQLite races | Memory capacity and control state conditions moved into atomic SQL statements. Cancel takes precedence over pause. Optional Postgres/Redis backends still require independent integration and concurrency verification. |
| Large JSON | Incremental parser grows read-ahead geometrically for large incomplete records, preserving bounded parsing and delimiter checks. Maximum record remains bounded by configured input budget. |

## Engineering and publication

- Developer-only test requirements are declared separately from the zero-dependency runtime lock. Manually triggered CI uses pinned first-party GitHub Actions, synthetic tests, read-only permissions and no deployment. CI has not run in GitHub.
- Incremental Ruff and mypy configuration is provided; whole-tree lint, annotation completion and formatting remain follow-up work. No mass automated formatting of security-sensitive code was attempted without a reviewed formatter.
- The TypeScript pin remains unchanged. The npm registry metadata and all platform package integrities could not be resolved here, so no fabricated lockfile or `build_verified` claim is included. Generate and review the lock and verify the exact compiler before production release.
- `uv.lock` records the dependency-free virtual project. This is not an empty dependency graph by mistake. Tests are deliberately separate.
- Release packaging now checks that the exact packaged bytes match a Git commit tree before recording its ID. An uncommitted archive legitimately has `source_commit: null`. Integrity hashes are not publisher signatures.
- Historical phase documents remain archived under `docs/history`, not active user instructions.

## Regex policy

Use structural parsing for identifiers, hex digests, dates, clocks, paths, package names, OOXML coordinates, header names, SQL identifiers and localisation tokens. Reuse shared validators instead of copying fixed expressions. Fixed Unicode lexical tokenisation and the tiny classifier's ASCII tokeniser remain intentional, linear C-regex operations. Credential signature heuristics and Markdown link scanning remain developer tools, not complete parsers or security assurances. Never accept user-supplied regex from workflow definitions. The localisation scanner supports simple braces, literal markup and a subset of printf formats; complex ICU, nested expressions and full arbitrary format grammars remain out of scope.

To inventory authored patterns using an already reviewed TypeScript installation:

```sh
python tools/regex_inventory.py --typescript-compiler /path/to/typescript
```

The scanner covers direct Python `re` calls and JavaScript/TypeScript regex literals and constructors, excluding generated assets. It cannot prove the absence of patterns constructed dynamically or hidden behind other APIs. No code or third-party packages are executed from the scanned source.
