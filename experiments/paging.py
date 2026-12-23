"""Measure copied row reads under a Linux container memory limit."""
import argparse
import json
from pathlib import Path
import resource
import tempfile
from time import perf_counter_ns

import numpy as np

from vec_db.storage import HNSWIndex, VecStore
from .compare_graph import rss_kib
from .precision import mapped_rss


def values(ids, dim):
    """Generate any row independently for a bounded correctness oracle."""
    columns = np.arange(dim, dtype=np.uint32)
    data = np.asarray(ids, dtype=np.uint32)[:, None] * 1664525 + columns * 1013904223
    return (data ^ (data >> 16)).astype("f") / np.float32(2**32)


def build(path, backend, count, dim):
    """Stream fixture creation without holding an extra full data matrix."""
    if backend == "store":
        target = VecStore(path, dim, count)
    else:
        target = HNSWIndex(dim, count, space="l2", m=12, ef_construction=48)
    for start in range(0, count, 512):
        ids = np.arange(start, min(start + 512, count))
        rows = values(ids, dim)
        if backend == "store":
            target.add_batch(rows)
        else:
            target.index.add_items(rows, ids, num_threads=1)
    return target


def read(target, ids, block):
    """Use ordinary single-row paging or batches of at most block requested IDs."""
    if isinstance(target, VecStore):
        if block == 1:
            return np.stack([target.get(idx) for idx in ids])
        return target.get_batch(ids)
    return np.asarray(target.index.get_items(ids), dtype="f")


def measure(target, requests, dim, block):
    """Check every returned row outside timing and fault counters."""
    elapsed, minor, major = [], 0, 0
    for ids in requests:
        before = resource.getrusage(resource.RUSAGE_SELF)
        start = perf_counter_ns()
        output = read(target, ids, block)
        elapsed.append((perf_counter_ns() - start) / 1000)
        after = resource.getrusage(resource.RUSAGE_SELF)
        minor += after.ru_minflt - before.ru_minflt
        major += after.ru_majflt - before.ru_majflt
        np.testing.assert_array_equal(output, values(ids, dim))
    return {"p99_us": float(np.percentile(elapsed, 99)), "minor": minor, "major": major,
            "rss_kib": rss_kib(), "checked": len(requests)*len(requests[0])}


def benchmark(args, path):
    """Use the same 64-ID requests for each strategy, including repeated IDs."""
    rng = np.random.default_rng(42)
    seq = np.arange(8192) % args.rows
    patterns = {"sequential": seq, "random": rng.integers(args.rows, size=8192),
                "filtered": (seq % ((args.rows + 12) // 13)) * 13}
    target = build(path, args.backend, args.rows, args.dim)
    results = {}
    try:
        for name, ids in patterns.items():
            result = measure(target, ids.reshape(-1, 64).tolist(), args.dim, args.block)
            if args.backend == "store":
                result["mapping_kib"] = mapped_rss(path)
            results[name] = result
    finally:
        if args.backend == "store":
            target.close()
    return results


def main():
    """Print the memory budget and per-pattern measurements as JSON."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backend", choices=["store", "graph"])
    parser.add_argument("--block", choices=[1, 64], type=int, default=64)
    parser.add_argument("--rows", type=int, default=8192)
    parser.add_argument("--dim", type=int, default=512)
    args = parser.parse_args()
    if args.backend == "graph" and args.block != 64:
        parser.error("The graph comparison uses 64-label gathers")
    budget = Path("/sys/fs/cgroup/memory.max")
    with tempfile.TemporaryDirectory() as root:
        results = benchmark(args, Path(root) / "vectors.bin")
    limit = budget.read_text("utf8").strip() if budget.exists() else None
    print(json.dumps({"settings": vars(args), "results": results,
                      "memory_limit": limit}))


if __name__ == "__main__":
    main()
