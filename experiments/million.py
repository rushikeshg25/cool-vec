"""Compare four cosine search strategies on a seeded, streamed Linux workload."""
import argparse
from functools import partial
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import resource
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np

from vec_db import VecDB

HNSW = {"m": 8, "ef_construction": 40, "ef": 80}
IVF = {"nlist": 64, "nprobe": 4}
PQ = {"levels": 16, "rerank": 8}
BATCH = 128


def graph_settings(args):
    """Keep the construction settings fixed for direct recall comparisons."""
    if getattr(args, "profile", "baseline") == "recall":
        return {**HNSW, "ef": 3200}
    return HNSW


def ivf_settings(args):
    """Allow query-dependent probes without changing the trained partition."""
    if getattr(args, "profile", "baseline") == "recall":
        return {**IVF, "nprobe": "auto"}
    return IVF


def pq_settings(args):
    """Use the full byte range while holding code width and reranking fixed."""
    if getattr(args, "profile", "baseline") == "recall":
        return {**PQ, "levels": 256, "refine": True}
    return PQ


def workload(args):
    """Stream either reproducible noise or two independent local embedding arrays."""
    count = 1 + args.queries + args.warmup
    path = getattr(args, "dataset", None)
    if path is None:
        dim = 32 if args.dim is None else args.dim
        data_seed, query_seed = np.random.SeedSequence(args.seed).spawn(2)
        rng = np.random.default_rng(data_seed)
        queries = np.random.default_rng(query_seed).standard_normal((count, dim), dtype=np.float32)
        return lambda _, n: rng.standard_normal((n, dim), dtype=np.float32), queries

    train, test = path / "train.npy", path / "test.npy"
    if train.samefile(test):
        raise ValueError("Provide separate training and query files")
    vectors, queries = (np.load(p, allow_pickle=False, mmap_mode="r") for p in (train, test))
    for array in (vectors, queries):
        if not isinstance(array, np.ndarray) or array.ndim != 2 or array.dtype.kind != "f":
            raise ValueError("Expected two rank-2 floating-point NumPy arrays")
    dim = vectors.shape[1]
    if not dim or queries.shape[1] != dim or args.dim not in (None, dim):
        raise ValueError("Mismatched embedding dimensions")
    if len(vectors) < args.rows or len(queries) < count:
        raise ValueError("Insufficient rows for requested data, queries and warmup")
    return lambda start, n: vectors[start:start+n], np.ascontiguousarray(queries[:count], dtype="f")


def ingest(db, batch, rows):
    """Time streaming ingest and graph construction, then the final checkpoint."""
    db.hnsw.index.set_num_threads(1)
    start = perf_counter()
    for offset in range(0, rows, BATCH):
        size = min(rows - offset, BATCH)
        db.add_batch(batch(offset, size))
    elapsed = perf_counter() - start
    start = perf_counter()
    db.checkpoint()
    return {"ingest_seconds": elapsed, "rows_per_second": rows / elapsed,
            "checkpoint_seconds": perf_counter() - start}


def measure(search, queries, args, truth):
    """Keep cold calls, warmups and recall calculations outside timed samples."""
    start = perf_counter()
    search(queries[0], args.k)
    cold = perf_counter() - start
    for query in queries[1:1 + args.warmup]:
        search(query, args.k)
    times, labels = [], []
    for query in queries[1 + args.warmup:]:
        start = perf_counter()
        hits = search(query, args.k)
        times.append(perf_counter() - start)
        labels.append({row["id"] for row in hits})
    if truth is None:
        if any(len(ids) != args.k for ids in labels):
            raise RuntimeError("Incomplete exact baseline")
        truth = labels
    recall = [len(found & expected) / args.k for found, expected in zip(labels, truth)]
    return {"first_query_seconds": cold, "qps": len(times) / sum(times),
            "recall_at_k": float(np.mean(recall)),
            "underfilled": sum(len(ids) < args.k for ids in labels),
            "latency_ms": dict(zip(("p50", "p95", "p99"),
                                   np.percentile(times, [50, 95, 99]) * 1000))}, truth


def run(args):
    """Build in a new temporary directory and reopen the checkpoint for all searches."""
    batch, queries = workload(args)
    options = {"dim": queries.shape[1], "capacity": args.rows,
               "index_settings": graph_settings(args),
               "checkpoint_every": args.rows + 1, "space": "cosine"}
    with TemporaryDirectory(prefix="slate-bench-") as directory:
        with VecDB(directory, **options) as db:
            results = ingest(db, batch, args.rows)
            results["dimension"] = db.dim
            results["vector_fingerprint"] = db.store.fingerprint()
            results["query_sha256"] = hashlib.sha256(queries).hexdigest()
        start = perf_counter()
        with VecDB(directory, **options) as db:
            results["restart_seconds"] = perf_counter() - start
            if db.count != args.rows:
                raise RuntimeError("Unexpected row count after restart")
            db.hnsw.index.set_num_threads(1)
            methods = {"exact": db.exact, "hnsw": db.search,
                       "ivf_flat": partial(db.ivf_search, **ivf_settings(args)),
                       "pq": partial(db.pq_search, **pq_settings(args))}
            truth = None
            results["search"] = {}
            for name, search in methods.items():
                results["search"][name], truth = measure(search, queries, args, truth)
            results["index_cache"] = db.stats()["index_cache"]
            results["allocated_bytes"] = sum(p.stat().st_blocks * 512
                                             for p in Path(directory).iterdir() if p.is_file())
    results["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return results


def main():
    """Emit one JSON report. Use --rows for a smaller smoke run."""
    parser = argparse.ArgumentParser(description=__doc__)
    defaults = {"rows": 1_000_000, "dim": None, "queries": 10, "warmup": 1, "k": 10, "seed": 42}
    for name, default in defaults.items():
        parser.add_argument("--" + name, type=int, default=default)
    parser.add_argument("--profile", choices=("baseline", "recall"), default="baseline")
    parser.add_argument("--dataset", type=Path, help="Directory containing train.npy and test.npy")
    args = parser.parse_args()
    if (min(args.rows, args.queries, args.k) < 1 or args.k > args.rows
            or (args.dim is not None and args.dim < 1)
            or min(args.seed, args.warmup) < 0):
        parser.error("expected positive sizes, k <= rows and nonnegative warmup and seed")
    try:
        results = run(args)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    dim = results.pop("dimension")
    print(json.dumps({
        "config": {**vars(args), "dim": dim, "dataset": "npy" if args.dataset else "gaussian",
                   "batch": BATCH, "metric": "cosine", "hnsw": graph_settings(args),
                   "ivf_flat": ivf_settings(args),
                   "pq": {**pq_settings(args), "parts": min(8, dim)}},
        "system": {"platform": platform.platform(), "cpus": os.cpu_count(),
                   "python": platform.python_version(), "numpy": np.__version__,
                   "hnswlib": version("hnswlib"), "hnsw_threads": 1,
                   "openblas_threads": os.getenv("OPENBLAS_NUM_THREADS"),
                   "omp_threads": os.getenv("OMP_NUM_THREADS")},
        "results": results,
    }, allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
