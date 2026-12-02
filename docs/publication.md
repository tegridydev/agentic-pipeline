# Public source publication

Publish the project as a public preview, not a production security certification. Keep the application private and loopback-only even when its source is public.

## Review a clean source tree

```sh
python tools/publication_check.py
python tools/verify.py --full --report ../verification.json
python tools/build_release.py ../agentic-pipeline-source.zip
python tools/build_release.py ../agentic-pipeline-source.zip --verify
```

The publication check scans the permitted source inventory for recognisable credential patterns and checks relative Markdown file links. It is a narrow heuristic, not a comprehensive credential scan or vulnerability assessment. The package builder excludes workspace state, generated local reports and cache directories. It rejects selected private configuration filenames, links, unsafe archive paths and case/normalisation collisions. It assumes an offline, trusted checkout without concurrent writers. Arbitrary secrets can still occur in otherwise valid source files. Manually inspect all staged files and any existing Git history before publication.

`RELEASE-MANIFEST.json` is generated for the distribution archive only. Do not commit it or detached checksums as source. A checksum detects corruption but is not a signature or publisher attestation. Do not infer that a `--full` pass closes the native and manual acceptance gates.

## Review Git before publishing

Use the extracted archive in a clean directory, or deliberately merge it into the existing checkout. Do not copy private state from a working workspace. Never stage credentials, models, session URLs, user data, local logs, generated reports or private snapshots.

```sh
git status --short --untracked-files=all
git add --dry-run .
```

After inspection, stage only the intended changes, review the staged diff and commit manually. A source archive does not include prior commit history; this review cannot certify secrets in existing repository history. If a credential has ever been committed, revoke or rotate it and address the historical exposure before making the repository public.

Enable GitHub private vulnerability reporting and secret scanning/push protection where available. Review Dependabot proposals rather than automatically merging them. The repository has no automatic build or deployment workflows. See [GitHub repository security settings](https://docs.github.com/en/code-security/getting-started/quickstart-for-securing-your-repository) and [private vulnerability reporting](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository).

## Before declaring stable

Complete the [native release acceptance checklist](acceptance-checklist.md). Preserve the reviewed security floors, runtime approval requirements and explicit external-provider permissions. Do not advertise mock-provider results as real-model accuracy or historical timings as current benchmarks.
