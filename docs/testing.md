# Acceptance testing

Use a fresh checkout and a private, disposable workspace. Do not start with customer or sensitive data. If using a release archive, verify its accompanying checksum for corruption detection. A checksum is not a publisher signature.

## 1. Check your system

```sh
python agentic.py preflight
python agentic.py security-check
```

If the runtime fails, run `python agentic.py runtime-setup --plan` and review the proposed asset and digest, then `python agentic.py runtime-setup` to approve the download. For a noninteractive terminal use `--approve-download` after reviewing the plan. On a subsequent launch the app verifies and selects the installed interpreter automatically. Do not use the development override. See [setup](setup.md) for supported platforms and local launch instructions.

```sh
python agentic.py
```

The terminal opens the numbered menu after setup. Choose 2 to run a sample workflow directly, or choose 1 to launch Studio. Studio prints a loopback URL and a separate session key. Open the URL on the same computer and paste the key into the sign-in form. Keep the terminal open and do not share the session token. A forwarded browser URL is intentionally unsupported. Setup creates missing files and keeps existing configuration.

## 2. First offline workflow

Open Overview, choose the built-in sample and run it. Check output and execution history. Import a harmless CSV (e.g. duplicate rows), select Clean and deduplicate, choose JSONL or CSV output, generate and edit the graph, validate it, run and preview the output. Save the draft and a named workflow. Restart Studio and ensure draft and history persist. Create a short interval schedule and a file-event trigger against synthetic files, enable the worker and verify output. Stop the worker after the test. Close Studio with Ctrl+C and let active work finish before reopening. Also save a quick workflow in the CLI and check that it appears on Studio Overview.

## 3. Local AI

Open Local AI. Use managed setup or explicitly connect an already installed and reviewed runtime. For managed installation, select a small model that fits your hardware, review the runtime/model digests and license, approve downloading, and wait for capability probes to complete. This step requires internet. Linux managed setup requires Python 3.14+ with Zstandard. Record any archive or runtime failures; do not disable checks. Verify structured JSON and tool support using synthetic probes. Generate a simple extraction workflow, run it, inspect output, stop/reopen Studio and check automatic managed restart. For genuine offline verification block outbound traffic at OS level after installation; do not block loopback. A local endpoint alone cannot prove offline inference.

## 4. Security and reporting

```sh
python agentic.py audit
python agentic.py sbom
# Explicit online scan: sends installed and declared package names and versions to OSV
python agentic.py preflight --online
```

An empty distribution list does not audit the OS, Python, native libraries or model server. Optional database drivers are not included or security-cleared. Do not install them for the initial acceptance run. A live OSV failure is incomplete, not a pass.

If something fails, report OS/version, CPU/RAM, `uv --version`, `python agentic.py security-check` output, action taken, expected/actual behaviour and redacted error. Never share session tokens, API keys, raw sensitive records, model credentials or full workspace snapshots. Keep the API bound to loopback and do not use a public tunnel.


Use a fresh workspace with this baseline. Verify the sample, restart, snapshot/restore and local AI before using real data. See [verification](verification.md) for outstanding release gates.

## Intelligence regression and campaign tests

Run `python -m pytest -q tests/test_intelligence.py tests/test_intelligence_adapters.py`. The campaign benchmark `python benchmarks/intelligence.py --cases 500` exercises all ten real native graphs using synthetic mock replies. Independently evaluate real-model quality, source validity, context limits and native performance before production use.
