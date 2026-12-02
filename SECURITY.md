# Security policy

Agentic Pipeline is a local application in active development. Run it on a private workstation, keep the API and inference services bound to loopback, and do not expose them to public networks.

Use a reviewed Python runtime and keep the operating system, browser and inference engine updated. Passing the version checks does not guarantee the absence of vulnerabilities. Start with synthetic data and do not bypass the security policy for normal use.

## Reporting a vulnerability

If private vulnerability reporting is enabled, use the Security tab in the [repository](https://github.com/tegridydev/agentic-pipeline/security). Otherwise, request a private reporting channel from the maintainer without disclosing vulnerability details publicly.

Include the affected version, operating system, reproduction steps and a minimal synthetic example. Never include session URLs, credentials, private data or full workspace snapshots.

See [security architecture](docs/security.md) and [verification](docs/verification.md) for the trust boundaries and outstanding checks.
