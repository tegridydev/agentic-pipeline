# Verification

A successful manual developer verification and publication review supports distributing the public preview source. It is **not a certified production release**. The verifier reports developer tests independently from native runtime, reviewed build, real-model and manual acceptance gates.

## Reproduce the checks

```sh
python tools/publication_check.py
python tools/verify.py --full --report ../verification.json
```

The developer verifier runs the Python regression suite, targeted security tests, frontend tests and type checking, stylesheet comparison, source and manifest checks, ten synthetic reference workflows and benchmarks. It does not install dependencies or perform live advisory checks. Optional developer tools must be supplied independently.

Use `python tools/verify.py --release` for the deliberately fail-closed stable-release gate. A passing `--full` result does not imply `release_ready: true`.

## Acceptance not established by developer tests

- Fresh installation and runtime reuse on native supported platforms, including Apple Silicon and Windows.
- Live browser HTTP/CSP acceptance and accessibility review.
- Real local-model inference, semantic accuracy and OS-level offline acceptance.
- Verified frontend compiler provenance, lockfile and clean reproducible build with the reviewed compiler.
- Fresh complete advisory review of native libraries, operating system, browser and optional inference and database runtimes.

Use [acceptance checklist](acceptance-checklist.md) and [testing](testing.md) to collect evidence. See [publication](publication.md) for source-upload checks. The [historical verification notes](history/verification-legacy.md) retain earlier observations; do not use them as current-release evidence.
