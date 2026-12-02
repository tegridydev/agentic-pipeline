# Storage and retrieval

Execution state remains in `.pipeline/runs.sqlite`; artifacts remain in `.pipeline/blobs`. The journal is initialised transactionally using schema 2; incompatible journals are rejected. The `Store` facade dispatches memory/cache operations to separate adapters in `backends.py` and `database_adapters.py`. Engine history/counter queries use repository methods, and the automation scheduler uses SQLite-specific code. This is not a database-independent execution journal.

## Native options

- `memory=sqlite`: persistent scopes. Optional `retrieval=fts5` creates and populates an index transactionally; triggers maintain it across updates/deletes. BM25 results are filtered by scope. `retrieval=lexical` uses term matching.
- `memory=json`: private state directory `.pipeline/memory-json`, one bounded JSON file per scope, lock and atomic write; maximum 1000 entries / 8 MiB per scope, 64 KiB per value.
- `memory=ram`: process-local bounded store, up to 16 scopes, 2 MiB per scope, values copied at API boundary. Restart clears memory. Separate processes do not share it.
- `memory=disabled`: reads return empty, writes fail.
- `cache=ram`: process-local LRU of up to 1000 artifact descriptors; artifact contents still on disk. All hits verify content integrity. `cache=disabled` ignores lookups and writes.

## Optional PostgreSQL memory (not live-tested)

Install and verify an appropriate `psycopg` driver in a user-managed Python environment, and configure a PostgreSQL server on 127.0.0.1. A dedicated account/database must have permissions to create and operate its `pipeline_memory_v1` table. Set `PIPELINE_PG_PORT` (default 5432), `PIPELINE_PG_DATABASE` (pipeline), `PIPELINE_PG_USER` (pipeline), `PIPELINE_PG_PASSWORD`. The adapter does not accept a user-supplied SQL query or remote host. It namespaces rows by workspace path hash and scope, uses parameter binding, transactions, scope advisory locks and timeouts. Lexical retrieval only. Credential values are never delivered to the browser. Local proxies/tunnels are not covered by local-only assurances. Do not configure one unless the intended privacy boundary is understood.

## Optional Redis / Valkey cache (not live-tested)

Install and audit the `redis` client in your own environment. Configure a loopback server, `PIPELINE_REDIS_PORT` (6379) and `PIPELINE_REDIS_PASSWORD` if required. This is a disposable artifact-descriptor index, not a durable execution queue or agent memory. Entries expire after one day, sorted inventory is bounded, verified hits use local artifacts. Cache errors during get/put are treated as misses; management operations report failures. Older descriptors outside the inventory may persist until TTL expiry. No live compatibility or eviction-policy guarantees are made.

## Safe switching

1. Stop every Studio/CLI/automation worker using the workspace.
2. Back up the entire workspace including `.pipeline` and artifacts. The Studio Settings journal backup creates a consistent SQLite snapshot but does not include blobs or alternate backend data. Keep it private: snapshots can contain sensitive input and memory.
3. Select a backend in Settings. The app checks FTS5 availability or explicitly probes optional local services before writing `storage.json`.
4. Existing memory/cache data is left in the previous backend. Switching back restores access to that data. There is no automatic cross-backend migration, remote backup or restore operation yet. Use memory list/set for reviewed small transfers; do not assume list returns all entries (100 maximum). Cross-backend transfer, PostgreSQL execution, distributed locks and persistent indexed knowledge bases are outside the current scope.

## Artifacts and embedding cache

Completed nodes retain content-addressed JSONL artifacts and lineage. SHA-256, record count and size checks are retained. The journal indexes artifact digest expressions; history/events have bounded queries. Cache eviction removes descriptors, not historical blob files. Orphan discovery is advisory, not automated deletion.

`hybrid_retrieve` ranks up to 256 candidates using lexical overlap and cosine similarity. Each record is limited to 8,000 characters and the collection to 2 MiB (or the lower pipeline limit); embeddings are requested in batches of eight. With `persist_embeddings: true`, only digest-pinned native Ollama models qualify. Cache keys include model configuration and text. Up to 2,048 entries / 32 MiB payload are retained. `APV` version 1 stores exact little-endian Float64 values; `APJ` version 1 stores canonical JSON bytes for integer-containing vectors to preserve exact numeric types and values. Both are tagged BLOBs, validated on read. Query embedding still requires live inference. There is no global vector index.

## Backup and restore

Stop all workspace writers, automation workers and inference processes. Back up to a new directory outside the workspace, then restore to another new directory:

```sh
python agentic.py --root /path/workspace workspace backup /path/snapshot --offline-confirm
python agentic.py --root /path/snapshot workspace restore /path/restored --offline-confirm
```

Snapshots preserve inputs, outputs, workflows, local journal, artifacts, JSON memory, drafts, preferences and model/storage configurations. They exclude external databases, volatile RAM, OS credentials, inference binaries and weights. Restore verifies lengths, hashes, path collisions, journal schema/integrity and artifact references. Backups are unencrypted and unauthenticated; trust the source.
