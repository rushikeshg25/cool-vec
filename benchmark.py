"""Reproducible local engine benchmark. Outputs one JSON document on stdout."""
import argparse
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import resource
import tempfile
from time import perf_counter

import numpy as np

os.environ.setdefault("DB_URI", "sqlite://")
from vec_db import VecDB  # pylint: disable=wrong-import-position
from vec_db.storage.wal import FRAME, CHECK  # pylint: disable=wrong-import-position


def measure_search(db, queries, args):
    """Compare approximate and exact results on the same eligible IDs."""
    db.hnsw.index.set_ef(args.ef)
    eligible = range(0, db.count, args.stride)
    count = min(len(eligible), args.k)

    def search(query):
        if args.stride == 1:
            return {row["id"] for row in db.search(query, count)}
        labels, _ = db.hnsw.index.knn_query(
            query, k=count, filter=eligible.__contains__, num_threads=1
        )
        return set(labels[0])

    for query in queries[:args.warmup]:
        search(query)
    times, recalls = [], []
    for query in queries[args.warmup:]:
        start = perf_counter()
        found = search(query)
        times.append(perf_counter() - start)
        truth = {row["id"] for row in db.exact(query, count, eligible)}
        recalls.append(len(found & truth) / len(truth))
    return {
        "recall_at_k": float(np.mean(recalls)), "qps": len(times) / sum(times),
        "latency_ms": dict(zip(("p50", "p95", "p99"), np.percentile(times, [50, 95, 99])*1000)),
    }


def ingest(db, rows, interval):
    """Measure build time including durability and the final checkpoint."""
    snapshots = 0
    start = perf_counter()
    for number, row in enumerate(rows, 1):
        db.add(row)
        if number % interval == 0 or number == len(rows):
            if number % interval:
                db.checkpoint()
            snapshots += (db.db_path / "hnsw.index").stat().st_size
    elapsed = perf_counter() - start
    allocated = sum(path.stat().st_blocks * 512 for path in db.db_path.iterdir())
    frames = rows.nbytes + len(rows) * (FRAME.size + CHECK.size)
    return {"build_seconds": elapsed, "inserts_per_second": len(rows) / elapsed,
            "allocated_bytes": allocated, "bytes_per_vector": allocated / len(rows),
            "snapshot_bytes": snapshots,
            "payload_write_amplification": (snapshots + frames + rows.nbytes) / rows.nbytes}


def run(args, directory):
    """Generate deterministic independent rows and queries in a temporary store."""
    rng = np.random.default_rng(args.seed)
    rows = rng.standard_normal((args.rows, args.dim), dtype=np.float32)
    queries = rng.standard_normal((args.queries + args.warmup, args.dim), dtype=np.float32)
    db = VecDB(directory, args.dim, args.rows, checkpoint_every=args.interval)
    results = ingest(db, rows, args.interval)
    db.close()
    del db
    start = perf_counter()
    db = VecDB(directory, args.dim, args.rows)
    results["restart_seconds"] = perf_counter() - start
    results.update(measure_search(db, queries, args))
    db.close()
    results["peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return results


def main():
    """Print a machine-readable run including runtime and hardware information."""
    parser = argparse.ArgumentParser(description=__doc__)
    defaults = {"rows": 200, "dim": 32, "queries": 20, "seed": 42, "warmup": 5,
                "k": 10, "ef": 50, "stride": 1, "interval": 1000}
    for name, default in defaults.items():
        parser.add_argument("--" + name, type=int, default=default)
    args = parser.parse_args()
    if min(vars(args).values()) < 1:
        parser.error("all arguments must be positive integers")
    with tempfile.TemporaryDirectory() as directory:
        results = run(args, Path(directory))
    print(json.dumps({
        "scope": "engine", "config": vars(args), "results": results,
        "system": platform.platform(), "cpus": os.cpu_count(),
        "python": platform.python_version(), "numpy": np.__version__,
        "hnswlib": version("hnswlib"), "M": 32, "ef_construction": 200,
    }, indent=2))


if __name__ == "__main__":
    main()
