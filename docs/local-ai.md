# Local AI and runtime connections

## Research and design (2 December 2026)

Unsloth Desktop and Studio demonstrate a useful pattern: a no-code model hub, device-appropriate model/quantisation choice, guided download and model controls. Pipeline adapts that interaction design without importing training, GPU drivers or desktop runtimes. The research examined public documentation and source descriptions, not an interactive Unsloth installation.

Sources:
- [Unsloth Desktop](https://unsloth.ai/) and [Studio documentation](https://unsloth.ai/docs/new/studio)
- [Ollama chat](https://docs.ollama.com/api/chat), [tool calling](https://docs.ollama.com/capabilities/tool-calling), [embeddings](https://docs.ollama.com/api/embed), [list](https://docs.ollama.com/api/tags), [pull](https://docs.ollama.com/api/pull)
- [LM Studio native API](https://lmstudio.ai/docs/developer/rest), [list](https://lmstudio.ai/docs/developer/rest/list), [load](https://lmstudio.ai/docs/developer/rest/load), [unload](https://lmstudio.ai/docs/developer/rest/unload)
- [llama.cpp server](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- [MLX LM server](https://github.com/ml-explore/mlx-lm/blob/main/mlx_lm/SERVER.md), [vLLM](https://docs.vllm.ai/en/stable/serving/openai_compatible_server/), [SGLang](https://docs.sglang.ai/), [LocalAI](https://localai.io/docs/)
- [Jan](https://docs.jan.ai/desktop/api-server), [Textgen](https://github.com/oobabooga/textgen), [KoboldCpp](https://github.com/LostRuins/koboldcpp), [Docker Model Runner](https://docs.docker.com/ai/model-runner/api-reference/)
- Model catalogue source links are included in `local_ai.CATALOGUE`; sizes are approximate published downloads, not VRAM requirements. Licences marked review require checking the original model card before distribution. Catalogue tags can change.

## Supported connection paths

| Runtime | Default URL | Integration |
|---|---|---|
| Ollama | http://127.0.0.1:11434 | Native chat, tags, embeddings, explicit pull |
| LM Studio | http://127.0.0.1:1234/v1 | Compatible chat/embedding; native list/load/unload |
| llama.cpp | http://127.0.0.1:8080/v1 | Compatible chat/embedding; native health |
| MLX LM | http://127.0.0.1:8080/v1 | Compatible preset |
| vLLM | http://127.0.0.1:8000/v1 | Compatible preset |
| SGLang | http://127.0.0.1:30000/v1 | Compatible preset |
| LocalAI | http://127.0.0.1:8080/v1 | Compatible preset |
| Unsloth | http://127.0.0.1:8888/v1 | Compatible preset; use actual exported URL |
| KoboldCpp | http://127.0.0.1:5001/v1 | Compatible preset |
| Jan | http://127.0.0.1:1337/v1 | Compatible preset |
| Textgen | http://127.0.0.1:5000/v1 | Compatible preset |
| Docker Model Runner | http://127.0.0.1:12434/engines/v1 | Compatible preset |
| Custom | user-defined loopback | Compatible preset |

Ports are editable and do not identify which runtime is actually listening. A runtime and selected model must be installed/configured independently. A compatible API does not imply every feature works. Some servers need special model templates or tool parsers. Use native health/list operations and explicit synthetic capability probes. No actual runtime processes were available for live inference during release testing.

Example llama.cpp launch, using a trusted local GGUF file and reviewed binary:

```sh
llama-server -m /path/to/model.gguf --host 127.0.0.1 --port 8080 -c 8192 --jinja
```

For embedding models configure the runtime's embedding mode separately. LM Studio: enable Developer server, keep it loopback-only, choose a locally installed model. Native model loading is available in the GUI and CLI; CLI unload accepts a previously loaded instance identifier.

```sh
uv run agentic.py local-ai lm-inventory
uv run agentic.py local-ai lm-load INSTALLED_MODEL_KEY --context 8192
uv run agentic.py local-ai lm-unload LOADED_INSTANCE_ID
```

For an authenticated server use `--key-env VARIABLE` or the GUI's environment-variable reference. No credentials are exposed to the frontend.

## Model profile

```json
{
  "local-primary": {
    "base_url": "http://127.0.0.1:11434",
    "model": "granite4.2:3b",
    "protocol": "ollama",
    "external": false,
    "tools": true,
    "structured": true,
    "require_local_model": true,
    "context_tokens": 8192,
    "temperature": 1.0,
    "top_p": 0.95,
    "timeout_seconds": 120
  }
}
```

Capability flags are user settings, not proof of successful tests. For native Ollama, final JSON is always validated by the harness. Native schema formatting is not combined with tool calls because server/model combinations differ. `thinking` is optional Boolean, `keep_alive_seconds` is optional integer (0 requests immediate unload). OpenAI-compatible presets configure context, thinking and residency in the server itself. Default provider concurrency is one; within an engine, aliases with the same configured local endpoint share its slot. This is not a global GPU scheduler across independent processes.

## Hybrid retrieval

Configure an embedding connection with `embeddings: true`; use the `hybrid_retrieve` node, with `model`, `query`, `limit`, `max_items` and `semantic_weight` settings. It combines cosine similarity and term-overlap ranking and retains source record positions. It is bounded to 256 candidate records, a maximum of 8000 characters per record, 2 MiB total or the pipeline's smaller byte limit, eight texts per embedding batch and 8192 vector dimensions. Chunk/filter larger corpora first. Model and token-estimate budgets apply. Opt-in persistent document embeddings are supported for digest-pinned native Ollama; see [storage](storage.md). There is no persistent knowledge-base index. Retrieval is not evidence of factual correctness.

## Benchmark

`local-ai benchmark CONNECTION --limit 320` runs 320 generated synthetic fixture variants across ten categories (structured output, extraction, classification, instruction following, arithmetic, routing, grounded QA, simple injection, abstention and tool arguments). It reports exact expected results, skipped cases, timings and available token usage; it does not execute tools. This is a bounded synthetic model-evaluation suite, and does not measure VRAM, real tool permissions, model loading or multi-agent orchestration quality. Real model results have not been generated. Full benchmarks can be slow on CPU-only systems.

## Managed provisioning

### Installation experience

1. Launch Studio in a supported patched Python environment. Deterministic workflows require no model.
2. Open Local AI, select the managed path, and choose a catalogue model (Granite 4.2 3B preferred for the lightweight profile).
3. Prepare installation. This is a small explicit HTTPS lookup of model metadata, not an install. The plan shows the exact runtime asset, model manifest SHA-256, sources, licence, weight size and required free disk.
4. Review and approve. One setup job performs runtime download, SHA-256 verification, safe extraction, startup/readiness, model pull, digest check and synthetic capability probes. The user can inspect status and cancel.
5. The successful setup saves a digest-named connection (e.g. `managed-granite4.2-3b-<digest prefix>`). It becomes available in the workflow model selector. Tool support is enabled only if the synthetic tool probe passes; workflow allowlists remain independent. Existing configurations are not overwritten.
6. Studio attempts to restart the approved installation on launch unless disabled in Settings. Use Start installed AI to retry. Runtime files are checked again, the installed model is verified and the synthetic required probe is repeated. This application restart path does not contact the model registry or download missing weights. It fails if the installed files or model are missing or changed.

The managed service runs only while its owner (Studio or the interactive terminal command) is active. Closing the browser tab does not stop the Studio host. Closing the host normally stops its child. Do not run a second manager at the same time.

### Reviewed portable runtime assets

Pinned Ollama **0.40.19**, official assets published 27 November 2026. Review date: 2 December 2026. The runtime is not bundled. The asset names and published SHA-256 values are embedded in `managed_ai.py`. Release source: https://github.com/ollama/ollama/releases/expanded_assets/v0.40.19

| OS | Architecture candidate | Archive |
|---|---|---|
| macOS | ARM64 / x86-64 | ollama-darwin.tgz |
| Linux | x86-64 | ollama-linux-amd64.tar.zst |
| Linux | ARM64 | ollama-linux-arm64.tar.zst |
| Windows | x86-64 | ollama-windows-amd64.zip |
| Windows | ARM64 | ollama-windows-arm64.zip |

These are selection rules, not certified hardware support. No published archive was extracted or executed here. Some real archives may contain symlinks or layouts that the fail-closed extractor rejects. Linux requires security-policy-compliant Python 3.14+ and its optional stdlib Zstandard module. No system decompressor, GPU driver, installer script, package manager or administrator elevation is invoked by the application. Standard archives only; dedicated ROCm, JetPack, MLX variants and GPU-specific optimisation are not managed by this version.

The model registry lookup uses the exact public catalogue tag (`https://registry.ollama.ai/v2/library/<family>/manifests/<tag>`). The manifest's bytes are hashed and its layers bounded. If this endpoint is unavailable, requires authentication, returns a different schema or the tag changes, setup fails safely. There is no unpinned automatic fallback. The model's licence must be reviewed at its linked source. Registry availability and actual tag/manifest conventions were not independently tested against the live registry in the container.

Official runtime security advisories reviewed: https://github.com/advisories/GHSA-fr42-jr2w-mx59 and https://github.com/advisories/GHSA-w8p2-phwr-px3r. The pinned release is a conservative dated choice, not a comprehensive advisory scan or security certification. Re-review upstream changes before upgrading pins. GitHub asset SHA-256 checks establish integrity against the pinned bytes, not independent publisher attestation.

### Storage and operations

```
.pipeline/managed-ai/
  owner.lock
  active.json
  runtimes/<archive-sha256>/receipt.json
  runtimes/<archive-sha256>/payload/
  models/
  runtime-home/
```

Use the private workspace, not a shared attacker-writable directory. The installer uses no global PATH modifications and does not install a system service. The runtime binds to 127.0.0.1:11435; if another service occupies that port, setup refuses to attach or stop it. A port-selection race remains possible with a malicious local process. The installer enforces an approximate model RAM requirement, free disk check, 4 GiB compressed archive bound, 12 GiB expanded archive bound and 32 GiB manifest size bound. The download reserve is model size plus 8 GiB. Memory/GPU fit estimates are not actual allocation measurements. Download progress for weights is per layer, not aggregate progress. The model server controls its own download, so disk space is not a hard quota and tag mutation can result in unapproved bytes being downloaded before final digest rejection.

Normal setup cancellation stops the owned child and cleans temporary archive staging. Verified runtime files and partial or fully downloaded model blobs can remain for a future attempt. No arbitrary deletion or automatic cleanup of downloaded weights occurs. A failed probe does not publish a new successful installation receipt. If a corrupt runtime receipt or files are detected, stop all managers and back up your workspace before removing only the affected runtime digest directory and preparing a new approved install. Do not delete the execution journal or unrelated model files. Unexpected process crashes may leave an orphan; use your OS to inspect and stop the exact process rather than blindly killing a port owner.

The child is configured with `OLLAMA_NO_CLOUD=1`, dedicated models/home, one parallel request, one loaded model, 8K context and a reduced environment. It is not isolated from the OS or the network. For stricter offline assurance, disable outbound networking for the runtime after initial provisioning and use a protected local workspace. Do not expose the unauthenticated inference API to the network. Existing external runtime presets remain available, but llama.cpp, LM Studio and other servers are connected rather than installed by this managed path.

### Terminal use

```
uv run agentic.py managed-ai install granite4.2:3b
uv run agentic.py managed-ai serve
```

Install requires an interactive terminal and plan approval. Both commands keep the child alive until Ctrl+C or failure. The CLI's `--allow-outdated-runtime` development flag does not bypass the managed installer policy. In a separate terminal, launch Studio and select the saved connection; the Studio manager only owns processes it started itself.


Actual runtime archives, real model inference and cross-platform installation remain unverified. See [verification](verification.md).

## Intelligence templates

Choose a reviewed local instruction-following model that passes structured-output probes for the ten intelligence workflows. Each case normally uses two calls. The mock benchmark is not a capability test for a real model. See [intelligence](intelligence.md).
