<a name="slate-vec-db"></a>

<h1 align="center">
  <img src="docs/slate.svg" width="100%" alt="Slate Vec DB — Embedded vector search for Python">
</h1>

<p align="center">
  <a href="https://github.com/rushikeshg25/slate-vec-db/actions/workflows/pylint.yml"><img src="https://github.com/rushikeshg25/slate-vec-db/actions/workflows/pylint.yml/badge.svg?branch=main" alt="Tests and lint on main"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/Python-3.12%2B-3776AB" alt="Python 3.12 or newer"></a>
  <a href="docs/storage.md"><img src="https://img.shields.io/badge/platform-Linux-216c69" alt="Platform Linux"></a>
  <a href="docs/api-demo.md"><img src="https://img.shields.io/badge/API-FastAPI-009688" alt="FastAPI service"></a>
</p>

<p align="center">
  <a href="#quickstart"><strong>Quickstart</strong></a> ·
  <a href="#interactive-demos">Demos</a> ·
  <a href="docs/search.md">Search guide</a> ·
  <a href="docs/collections.md">Collections</a> ·
  <a href="docs/api-demo.md">HTTP API</a> ·
  <a href="docs/benchmarks.md">Benchmarks</a>
</p>

**Slate Vec DB** stores vectors on disk and searches them directly from Python.
Filter records by metadata, compare approximate results with an exact scan,
or serve the same engine through an authenticated FastAPI application.

## Quickstart

Use Linux, Python 3.12 or later and [uv](https://docs.astral.sh/uv/).
Building `hnswlib` from source requires a C++ compiler and Python development headers.

```sh
git clone https://github.com/rushikeshg25/slate-vec-db.git
cd slate-vec-db
uv sync --frozen
```

The embedded database runs without a server, provider account or API key.
Try this example from the repository root. Each vector represents a drink's
sweetness and acidity on a scale of 0 to 10.

```sh
uv run --frozen python - <<'PY'
from tempfile import TemporaryDirectory
from vec_db import Catalog

with TemporaryDirectory() as root:
    catalog = Catalog(root, owner="demo")
    with catalog.create("drinks", dim=2, space="l2", capacity=8) as drinks:
        drinks.add([2, 1], record_id="tea", metadata={"iced": True})
        drinks.add([6, 8], record_id="lemonade", metadata={"iced": True})
        drinks.add([6, 7], record_id="cider", metadata={"iced": False})

    with catalog.open("drinks") as drinks:
        print(drinks.query([6, 7], k=1, where={"iced": True}))
PY
```

```text
[{'id': 'lemonade', 'distance': 1.0}]
```

Cider matches both numbers, but the filter keeps only iced drinks. Lemonade
differs by one point in acidity. The example reopens the collection before
searching. To keep the records, use a persistent directory in place of
`TemporaryDirectory()`.

## Choose a search method

A **metric** defines how to score two vectors. A **search method** decides
which vectors to compare. Use the same metric when measuring how closely an
approximate method matches the exact results.

| Search method | Embedded Python | How it selects candidates |
| --- | --- | --- |
| Exact scan | `db.exact(q, k=10)` | Scores every eligible vector. Use this as the reference for recall. |
| HNSW | `db.search(q, k=10)` | Follows links in a graph. A metric incompatible with the graph triggers an exact scan. |
| IVF-Flat | `db.ivf_search(q, k=10, nprobe=4)` | Checks nearby clusters. Probe more clusters to consider more rows. |
| Product quantization | `db.pq_search(q, k=10, rerank=4)` | Scans compressed codes, then scores up to 40 original vectors. |

Dense vectors support cosine, Euclidean, weighted Euclidean, Manhattan and
negative dot product. IVF-Flat and product quantization support cosine and
unweighted Euclidean. Use `BinaryDB` for packed bits with Hamming or Jaccard
distance. Lower distances rank first.

[Search options and examples](docs/search.md) · [Collection operations](docs/collections.md)

## Recall at one million vectors

How many of the ten exact nearest neighbors did each method return?
Each cell shows **baseline → recall profile** for cosine search on the
same rows and held-out queries.

| Method | Synthetic · 32D · 10 queries | GloVe · 25D · 50 queries |
| --- | ---: | ---: |
| HNSW | 34% → 98% | 90% → 100% |
| IVF-Flat | 57% → 98% | 94% → 100% |
| PQ | 26% → 83% | 54.8% → 96.4% |

These small samples illustrate the tradeoff. The recall profile searches
more of the HNSW graph and adapts IVF probes to the query. It also spends
more time training PQ codebooks while keeping eight bytes of codes per vector.
The default settings remain available. [Reproduce the comparison](docs/benchmarks.md#compare-recall-profiles)
or [inspect the measurements](https://github.com/rushikeshg25/slate-vec-db/pull/140).

## Interactive demos

Run `make demo` from the checkout. Both demos run locally without credentials.

- **[Flavor Lab](http://127.0.0.1:8787/)** — Adjust four taste ratings and
  open **Compare scores** to see why different metrics pick different dishes.
  Use **Compare searches** to explore recall across 1,200 recipe variations.
- **[Orbit](http://127.0.0.1:8787/orbit.html)** — Search a collection of text
  descriptions or select a point to find its nearest neighbors. The default
  encoder uses word overlap.

See the [demo guide](docs/playground.md) for guided examples and optional
embedding providers.

## Storage and deployment

The engine writes float32 vectors to memory-mapped files and records mutations
in a write-ahead log. Named collections use SQLite for public IDs and JSON
metadata. The HNSW graph uses `hnswlib`. The IVF-Flat and product quantization
implementations use NumPy.

- **Concurrency** — Run one writer process per data directory on a local
  filesystem. Reads can overlap on one handle. Writes and checkpoints are exclusive.
- **Index lifetime** — HNSW, IVF-Flat and PQ support persistent snapshots.
  IVF-Flat and PQ load on demand and refresh after writes. Live PQ searches keep
  the original vectors for rescoring.
- **HTTP service** — FastAPI pairs a vector directory with a SQL database
  for accounts and record ownership. Follow the [authenticated example](docs/api-demo.md)
  to run locally. Keep service data separate from embedded collections.

## Development

```sh
make test
uv run --frozen python benchmark.py
```

The test suite uses temporary stores. PostgreSQL integration tests run when
`COOL_VEC_TEST_POSTGRES` points to a dedicated test database. The benchmark
reports recall, latency and storage costs for a seeded workload. For a larger
comparison of exact search, HNSW, IVF-Flat and PQ, run the
[million-vector benchmark](docs/benchmarks.md#million-vector-comparison).

[Architecture](docs/project-guide/README.md) · [Storage and recovery](docs/storage.md) · [Operations](docs/operations.md) · [Backup and restore](docs/operations.md#offline-backup-and-restore) · [Roadmap](docs/roadmap.md)

Previously published on GitHub as `cool-vec`. The `vec_db` Python import,
v2 file format and existing environment variable names are unchanged.
