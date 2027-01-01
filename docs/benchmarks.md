[Docs](README.md) / [Why recall changes](project-guide/05-decisions.md)

# Benchmarks and experiments

Start with two questions. **How often does a faster search recover the
exact neighbors? How long does it take?** The following check uses 256
synthetic vectors and five measured queries. It runs the same four
methods as the million-vector experiment in a temporary store.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 uv run --frozen python -m experiments.million \
  --rows 256 --dim 8 --queries 5 --k 3
```

## Read a report

Open the printed JSON at `results.search`. For this small example, check
that `exact.recall_at_k` is 1 and `exact.underfilled` is 0. Each method has
its own entry. The timings depend on your machine.

| Field | Meaning | What to check |
| --- | --- | --- |
| `recall_at_k` | For each query, count IDs shared with the exact top k, divide by k and average across queries. | Two shared IDs out of three give 2/3 for that query. |
| `underfilled` | Number of queries with fewer than k unique results | A full list can still contain the wrong IDs. |
| `first_query_seconds` | Time for one first call, including any training and snapshot work | Keep it separate from warm requests. |
| `latency_ms.p50` | Median time for a measured query in milliseconds | Half of measured requests finish by this point. |
| `latency_ms.p95` and `p99` | Estimates of the slower end of the distribution | Five queries are too few to characterize rare slow requests. |
| `qps` | Measured queries divided by total timed search seconds | This loop issues one query at a time. |

The report also gives `results.allocated_bytes` for disk allocation and
`results.peak_rss_kib` for peak process memory in KiB. The latter includes
Python and work done during construction. A smaller index file need not
translate into an equal reduction in peak memory.

## Pick an experiment

- Use [benchmark.py](../benchmark.py) to measure individual inserts,
  checkpoints and graph search. The report puts search metrics directly
  under `results`.
- Use [experiments.million](../experiments/million.py) to compare exact,
  HNSW, IVF-Flat and PQ on the same queries.
- Use the [paging test](paging.md) to investigate reading known IDs under
  a memory limit. It answers a different question from nearest-neighbor search.

## Engine benchmarks on Linux

```bash
uv run --frozen python benchmark.py > smoke.json
OPENBLAS_NUM_THREADS=1 uv run --frozen python benchmark.py --rows 10000 --dim 128 --queries 200 --warmup 20 --k 10 --ef 80 --stride 2 --interval 1000 > larger.json
```

Use the same seed, hardware, BLAS thread settings and configuration when comparing revisions.
Each run creates a fresh temporary database. Build time includes insertions and a
final checkpoint. Restart measures a clean reopen. Queries after the discarded
warm-up use the same eligible IDs for HNSW and exact search. Stride 1 measures
VecDB search, larger strides measure the native filter over every nth label.
Latency and QPS exclude the exact reference, HTTP, embedding and SQL.
Peak RSS includes generated data and interpreter overhead. Allocation uses
filesystem blocks. Payload write amplification divides raw rows, redo frames
and serialized graph snapshots by raw vector bytes. It excludes headers,
manifests, checksums outside the log and filesystem overhead. Physical device
writes require separate measurement.

## Million-vector comparison

Run the suite in a fresh Linux process. Start with a smaller dataset to check
available memory and disk space. Set `TMPDIR` to choose a scratch filesystem.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 uv run --frozen python -m experiments.million --rows 10000 --queries 5 > comparison.json
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 uv run --frozen python -m experiments.million > million.json
```

The default run generates one million 32-dimensional float32 vectors in
batches of 128. A separate random stream generates held-out queries. The two
streams come from independent children of the same seed (42 by default). Change `--rows`, `--dim`, `--seed`, `--queries`,
`--warmup` and `--k` to compare workloads. The database lives in a new
temporary directory and is removed when the run exits normally.

- Ingestion includes random generation, durable writes and single-threaded
  HNSW construction. The final checkpoint and clean restart are timed separately.
- The first call per method includes any index training and publication.
  One further warmup is discarded by default. Each method then receives the
  same ten measured queries. The OS file cache can remain warm across methods.
- Recall@10 measures the fraction of exact neighbors recovered. PQ uses exact
  reranking. Underfilled counts queries with fewer than ten unique results.
  Both measures follow `--k`. Latency and throughput exclude recall computation.
- Disk allocation includes snapshots. Peak RSS covers the entire process.
  Repeat on the same machine with more queries before drawing conclusions
  about tail latency. Random Gaussian vectors can differ substantially from
  application embeddings.

### Compare recall profiles

Use `--profile baseline` (the default) for the original experiment and
`--profile recall` to spend more work on search and PQ training.
Both use M=8, construction breadth 40, 64 IVF lists, at most eight PQ parts
and eightfold PQ reranking. The recall profile increases HNSW search breadth
from 80 to 3,200, replaces four fixed probes with automatic IVF probing and
trains refined PQ codebooks with up to 256 entries instead of 16. It never
trains on the test queries. See [search settings](search.md) for tradeoffs.

```sh
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
uv run --frozen python -m experiments.million --profile baseline > baseline.json
uv run --frozen python -m experiments.million --profile recall > recall.json
```

Compare `vector_fingerprint` and `query_sha256` in the results, then check
that the row count, query count, warmup and k agree. The vector fingerprint
covers the store header and row checksums. The query digest covers all
float32 query bytes, including the first call and warmup.

### Real embeddings

Pass `--dataset DIRECTORY` containing two separate NumPy files. Use a matrix
of database vectors in `train.npy` and a held-out query matrix in `test.npy`.
Both must be rank-two floating-point arrays with the same number of columns.
Use nonzero vectors for cosine. The benchmark infers the dimension, reads
the first `--rows` vectors in batches and takes the first
`1 + warmup + queries` test rows in file order. The seed controls synthetic
data only. A fresh exact scan of the selected rows provides the reference.

For example, prepare the public [ANN-Benchmarks GloVe-25 dataset](https://github.com/erikbern/ann-benchmarks#glove-25-angular)
in a new directory. Only conversion needs h5py. Keep the data and local
reports outside the checkout.

```sh
export DATA="$(mktemp -d)"
curl -fL https://ann-benchmarks.com/glove-25-angular.hdf5 -o "$DATA/glove.hdf5"
uv run --no-project --with h5py --with numpy python - <<'CONVERT'
import os
from pathlib import Path
import h5py
import numpy as np

root = Path(os.environ["DATA"])
with h5py.File(root / "glove.hdf5", "r") as source:
    for split in ("train", "test"):
        np.save(root / split, source[split][:], allow_pickle=False)
CONVERT

export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
for profile in baseline recall; do
  uv run --frozen python -m experiments.million --dataset "$DATA" --queries 50 \
    --profile "$profile" > "$DATA/$profile.json"
done
```

## Reading the earlier million-row results

The [recall experiment](https://github.com/rushikeshg25/slate-vec-db/pull/140)
changed the search settings. The later [IVF-Flat](https://github.com/rushikeshg25/slate-vec-db/pull/142)
and [PQ](https://github.com/rushikeshg25/slate-vec-db/pull/143) experiment
kept the recall profile fixed and changed how the engine scores and selects
candidates. These are separate comparisons.

The latency runs compared revisions `2d25aeb` and `1f08b79` on one million
rows with cosine distance and `k=10`. The table shows median warm query
times in milliseconds for independently built stores. Synthetic used
ten measured queries and GloVe used fifty. Both versions returned the
same ordered IDs and distances in the recorded comparison. Neither run
underfilled any of the reported methods.

| Dataset | Method | Earlier p50 (ms) | Later p50 (ms) | Recall@10 in both |
| --- | --- | ---: | ---: | ---: |
| Synthetic, 32 dimensions | IVF-Flat | 376.37 | 49.04 | 98% |
| Synthetic, 32 dimensions | PQ | 333.21 | 84.10 | 83% |
| GloVe, 25 dimensions | IVF-Flat | 395.32 | 52.16 | 100% |
| GloVe, 25 dimensions | PQ | 148.81 | 165.30 | 96.4% |

**GloVe PQ was slower in the fresh runs.** Other workloads were active.
A separate check alternated the two revisions on one CPU for three passes
over the same queries. In that check GloVe PQ fell from 449.99 to
142.67 ms at the median. Different conditions changed the conclusion.
Use repeated measurements on your target hardware before estimating a
latency budget.

## Experimental Python HNSW

Run `OPENBLAS_NUM_THREADS=1 uv run --frozen python -m experiments.compare_graph python` and
repeat with `native`. Both build a cosine graph with M=12, construction
breadth 64 and query breadth 50. On a local 1,000 × 64 fixture and 50 held-out
queries, the Python version achieved 86% recall@10, 1,895 queries/s and a
0.55 s build. The native backend achieved 96.8%, 28,947 queries/s and 0.04 s.
Observed process RSS deltas were 2,024 and 2,976 KiB respectively. Small RSS
deltas include allocator effects and are not estimates at scale.

The experimental implementation preserves a bidirectional path at each level
when pruning neighbors. It reconstructs from ordered inputs on load and deletion.
Its JSON files are independent of production indexes. Keep the native default.

## Precision and memory experiment

Run `OPENBLAS_NUM_THREADS=1 uv run --frozen python -m experiments.precision ranking --rows 4000 --dim 256`.
Repeat in fresh processes with `store` and `graph` for separate memory measurements.
In an earlier local Linux run, a seeded sample of 50 queries produced these results.

| Rows × dimensions | Store allocated / mapped RSS (KiB) | Graph allocated / process RSS increase (KiB) |
| --- | ---: | ---: |
| 1,000 × 64 | 256 / 256 | 520 / 3,724 |
| 4,000 × 256 | 4,020 / 4,016 | 5,080 / 8,856 |

Store RSS counts mapped file pages. Native graph RSS also includes allocator
and worker overhead. Disk allocation uses filesystem blocks.

| Encoding at 4,000 × 256 | Retained bytes | Recall@10 | Median query (µs) |
| --- | ---: | ---: | ---: |
| float32 | 4,096,000 | 100% | 157 |
| float16 | 2,048,000 | 100% | 1,102 |
| int8 and float32 scales | 1,040,000 | 98.2% | 272 |
| float16 and float32 rerank | 6,144,000 | 100% | 1,133 |
| int8 and float32 rerank | 5,136,000 | 100% | 318 |

The isolated experiment ranks unit vectors by dot product and optionally scores
the best 40 candidates again using original values. Timings include conversions
during scoring. Retained bytes exclude query scratch buffers. These encodings
are experimental and incompatible with the v2 float32 file layout. Keep
float32 as the default until the trade-offs are measured on application data.

See [bounded read measurements](paging.md) for a reproducible Linux memory-pressure test and guidance on read lifetimes.
