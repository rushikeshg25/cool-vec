"""Run one graph backend per Linux process for comparable RSS deltas."""
import argparse
import json
from pathlib import Path
from time import perf_counter

import numpy as np

from vec_db.storage import HNSWIndex
from .graph import PythonHNSW


def rss_kib():
    """Read current resident size, including native allocations."""
    for line in Path("/proc/self/status").read_text("utf8").splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1])
    raise RuntimeError("RSS unavailable")


def sample(count, dim):
    """Generate deterministic unit vectors and held-out queries."""
    rows = np.random.default_rng(42).standard_normal((count + 50, dim), dtype="f")
    rows /= np.linalg.norm(rows, axis=1, keepdims=True)
    return rows[:count], rows[count:]


def compare(backend, count, dim):
    """Measure insertions and queries with the same graph parameters."""
    rows, queries = sample(count, dim)
    truth = np.argsort(-(queries @ rows.T), axis=1)[:, :10]
    baseline = rss_kib()
    start = perf_counter()
    graph = (PythonHNSW(dim) if backend == "python"
             else HNSWIndex(dim, count, m=12, ef_construction=64, ef=50))
    for label, row in enumerate(rows):
        graph.add(row, label)
    build = perf_counter() - start
    baseline = rss_kib() - baseline
    start = perf_counter()
    answers = [graph.search(query, 10)[0] for query in queries]
    qps = len(queries) / (perf_counter() - start)
    hits = sum(len(set(answer) & set(ref)) for answer, ref in zip(answers, truth))
    return {"backend": backend, "rows": count, "dim": dim, "build_s": build,
            "rss_delta_kib": baseline, "qps": qps, "recall": hits / truth.size}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", choices=["native", "python"])
    parser.add_argument("--rows", type=int, default=1000)
    parser.add_argument("--dim", type=int, default=64)
    args = parser.parse_args()
    print(json.dumps(compare(args.backend, args.rows, args.dim)))
