"""Linux storage and reduced-precision ranking measurements on unit vectors."""
import argparse
import json
from pathlib import Path
import tempfile
from time import perf_counter

import numpy as np

from vec_db.storage import HNSWIndex, VecStore
from .compare_graph import sample, rss_kib


def mapped_rss(path):
    """Read just the mapped file's resident pages from the Linux process map."""
    active = False
    total = 0
    for line in Path("/proc/self/smaps").read_text("utf8").splitlines():
        if "-" in line.split()[0]:
            active = line.endswith(str(path.resolve()))
        if active and line.startswith("Rss:"):
            total += int(line.split()[1])
    return total


def footprint(rows, path, backend):
    """Select one component per fresh process. Do not count input generation."""
    count, dim = rows.shape
    if backend == "store":
        storage = VecStore(path, dim, count)
        storage.add_batch(rows)
        resident = mapped_rss(path)
        storage.close()
    else:
        labels = np.arange(count)
        baseline = rss_kib()
        graph = HNSWIndex(dim, count)
        graph.add_batch(rows, labels)
        resident = rss_kib() - baseline
        graph.save(path)
    return {"component": backend, "rss_kib": resident,
            "bytes": path.stat().st_size, "allocated": path.stat().st_blocks * 512}


def encode(rows, mode):
    """Int8 uses one symmetric scale per row. Keep zero rows finite."""
    if mode == "int8":
        scales = np.max(np.abs(rows), axis=1)
        scales[scales == 0] = 1
        scales /= 127
        return np.rint(rows / scales[:, None]).clip(-127, 127).astype("i1"), scales
    return rows.astype(mode, copy=False), None


def ranking(rows, queries, mode, rerank):
    """Time scoring and optional exact reranking, excluding ground truth."""
    coded, scales = encode(rows, mode)
    truth = np.argsort(-(queries @ rows.T), axis=1)[:, :10]
    hits, latency = 0, []
    for query, expected in zip(queries, truth):
        start = perf_counter()
        values = coded @ query
        if scales is not None:
            values *= scales
        ids = np.argsort(-values)[:40]
        if rerank:
            ids = ids[np.argsort(-(rows[ids] @ query))]
        latency.append((perf_counter() - start) * 1e6)
        hits += len(set(ids[:10]) & set(expected))
    payload = coded.nbytes + (scales.nbytes if scales is not None else 0)
    return {"mode": mode, "rerank": rerank, "recall": hits / truth.size,
            "p50_us": float(np.median(latency)), "payload": payload,
            "retained_bytes": payload + (rows.nbytes if rerank else 0)}


def main():
    """Output JSON for a chosen matrix size."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["store", "graph", "ranking"])
    parser.add_argument("--rows", type=int, default=2000)
    parser.add_argument("--dim", type=int, default=128)
    args = parser.parse_args()
    rows, queries = sample(args.rows, args.dim)
    if args.mode == "ranking":
        result = [ranking(rows, queries, mode, rerank)
                  for mode in ("float32", "float16", "int8") for rerank in (False, True)
                  if mode != "float32" or not rerank]
    else:
        with tempfile.TemporaryDirectory() as folder:
            result = footprint(rows, Path(folder) / "fixture", args.mode)
    print(json.dumps({"rows": args.rows, "dim": args.dim, "result": result}))


if __name__ == "__main__":
    main()
