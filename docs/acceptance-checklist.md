# Native release acceptance evidence

Use a fresh checkout of the exact release archive. Record source checksum, OS/architecture, interpreter and native library versions, uv, browser, model/runtime versions, and dates. Report pass, fail, blocked, or not run for every gate. Do not use `--allow-outdated-runtime` for release acceptance. Never paste credential values or private session URLs into reports.

| Gate | Required observation |
|---|---|
| macOS ARM64 | Fresh approved install, cached runtime reuse, first example, clean shutdown |
| Windows x86-64 | Same sequence, native path/locking, no stale installation claim |
| Linux x86-64 | Same sequence, glibc runtime and offline reuse |
| macOS x86-64 | Same sequence |
| Linux ARM64 | Same sequence |
| Windows ARM64 | Same sequence |
| Studio | Actual local browser authenticated requests, CSP, invalid Origin/Host, navigation, keyboard operation and no console errors |
| Recovery | Process termination during deterministic batch, restart, resume, exact output; uncertain side effects never replayed |
| Storage | Backup/restore in a new workspace with writers stopped; hash mismatch rejected; disk-full publication remains atomic |
| Automation | Restart during claimed attempt, interruption reported, no implicit replay |
| Local AI | Explicitly installed reviewed runtime and pinned model, discovery, structured output, tools, timeout, cancellation |
| Offline AI | Repeat inference with OS-level non-loopback networking disabled; document isolation method |
| Build | Verified package lock, reviewed compiler, two clean builds, shipped JS matches |
| Advisories | Fresh package, native-library, browser, operating-system and optional provider review; report incomplete coverage |
| First run | Timed installation and first deterministic example; separate download time |
| Distribution | Two byte-identical source packages under same toolchain, verified detached checksum from trusted source |

This checklist is intentionally manual: the local verification runner cannot independently certify another machine or attest to an unobserved test. Attach the resulting evidence to the release review. All unsupported or unverified platforms must remain explicitly identified.

## Intelligence acceptance

Before using real data, verify each selected domain workflow against independent labelled cases, actual local-model output, evidence fidelity and resource limits; measure candidate recall for entity blocking and linguistic accuracy for translation. Validate the independent audit and human review steps. Mock fixtures do not close these gates.
