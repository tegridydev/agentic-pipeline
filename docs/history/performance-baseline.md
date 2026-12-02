# Large-scale performance baseline

This benchmark-only supplement preserves the v0.10.1 engine, schemas, runtime policy and default budgets. It adds `benchmarks/scale.py` and six small acceptance tests. No new runtime dependency, model download, public server or deployment is involved.

## Reproduce

Use an available developer interpreter directly for synthetic SDK testing. This is not native-runtime security acceptance. Run tests serially on an otherwise idle machine. Results are in JSON on stdout; the command exits nonzero if any expected result fails.

```sh
python3 benchmarks/scale.py --sizes 100000 1000000 --repeats 3
python3 benchmarks/scale.py --sizes 3000000 5000000 --repeats 1
python3 benchmarks/scale.py --scenario wide --sizes 250000 1000000 --repeats 1
python3 benchmarks/scale.py --scenario batch --sizes 100000 1000000 --repeats 1
python3 benchmarks/scale.py --scenario cache --sizes 100000 --repeats 2
python3 benchmarks/scale.py --scenario dag --sizes 1 --dag-nodes 256 --repeats 3
python3 benchmarks/scale.py --scenario limit --sizes 1000001 --repeats 1
python3 benchmarks/scale.py --sizes 100000 --repeats 1 --profile
python3 benchmarks/processors.py --records 1000000 --repeats 2
python3 -m pytest -q tests/test_scale_benchmark.py
```

The workload generates a CSV with pairs of duplicate IDs and identical padded strings, then imports, normalises, deduplicates and exports through the real engine. The output count and SHA-256 are compared against independently generated expected canonical JSONL. The wide scenario uses 256 characters rather than seven. The batch scenario checkpoints normalisation every 1,000 input records. The cache scenario uses the same workspace for two runs, with distinct output paths to avoid overwriting; both outputs are checked. The DAG scenario adds identity nodes in a linear chain. The limit scenario expects rejection at the normal 1,000,000-record budget and no output publication.

Each independent sample runs in a fresh Python process and temporary workspace; only cache's paired runs share a process. Fixture generation, expected digest generation, engine construction and final output verification are outside the timed engine execution. Wall and CPU time include workflow validation, input fingerprints, journal operations and node execution. Stage timings are derived from the journal event timestamps; medians for individual stages need not add exactly to median end-to-end time. RSS is process-wide high-water RSS (includes interpreter, setup and earlier warm-cache execution), not Python allocation size or system-wide memory. On Windows the RSS metric may be unavailable. Workspace bytes are logical file sizes measured at the end of each run before engine closure, including input, output, artifact blobs and SQLite sidecar files; they are not peak scratch usage or physically allocated filesystem blocks. Profile runs are separate from uninstrumented throughput results. Repeated samples are summarised by the median; single stress samples demonstrate feasibility, not latency distributions.

Larger runs deliberately raise their own artifact record cap and, when required, byte cap to 512 MiB. This does not alter production defaults (1 million records and 128 MiB per artifact). The narrow workload supports up to five million inputs; the wide workload supports up to one million. Reserve sufficient temporary disk space (several GiB). No existing user workspace is read or changed. The largest tested DAG is 256 nodes, the current schema maximum.

## Measured results

Linux x86-64, AMD EPYC 9V74, 4 vCPU cgroup quota, 4 GiB cgroup memory cap, Python 3.13.5 and SQLite 3.46.1. The narrow workload measured 1.339 s (100K, three runs), 12.968 s (1M, three runs), 40.089 s (3M, one run) and 66.410 s (5M, one run). The five-million-record run verified 2.5M outputs and reported about 101 MiB peak process RSS. One million wide records took 21.858 s and retained about 1.04 GiB of workspace files. At 1M narrow records, the stage medians were 3.256 s ingest, 3.949 s normalise, 5.772 s deduplicate and 0.080 s export. The record-cap test failed as expected at 1,000,001 records, with no published output or artifact blobs. The 256-node tiny-record chain completed in a median 0.435 s across three runs. The cached repeat at 100K took 0.369 s versus 1.356 s on the cold run; both cached transformations were reused. The 1M checkpointed workload took 21.716 s (one run), compared with the 12.968 s unbatched median.

[Documentation index](../README.md) · [Current intelligence suite](../intelligence.md) · [Verification history](../verification.md)
