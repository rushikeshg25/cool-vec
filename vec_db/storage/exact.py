"""Exact search independent of the graph."""
from itertools import batched

import numpy as np

from ..types import DistanceMetric
from .vec_store import validate_vector


def scores(rows, query, metric):
    """Compute one block in double precision."""
    if metric == DistanceMetric.DOT_PRODUCT:
        return -(rows @ query)
    if metric == DistanceMetric.EUCLIDEAN:
        return np.linalg.norm(rows - query, axis=1)
    if metric != DistanceMetric.COSINE:
        raise ValueError("Unknown distance metric")
    norms = np.linalg.norm(rows, axis=1)
    if (norms == 0).any():
        raise ValueError("Cosine distance requires nonzero vectors")
    return 1 - (rows @ query) / (norms * np.linalg.norm(query))


def top_k(  # pylint: disable=too-many-arguments
    store, query, k, candidates, *, metric, block_size
):
    """Scan unique eligible IDs, retaining at most one block plus k scores."""
    if not isinstance(k, int) or k < 1 or block_size < 1:
        raise ValueError("k and block_size must be positive")
    query = validate_vector(query, store.dim, metric == DistanceMetric.COSINE)
    query = query.astype(np.float64)
    best = {}
    for ids in batched(candidates, block_size):
        rows = store.get_batch(list(ids)).astype(np.float64)
        distances = scores(rows, query, metric)
        best.update(zip(ids, distances))
        best = dict(sorted(best.items(), key=lambda pair: (pair[1], pair[0]))[:k])
    return [{"id": int(i), "distance": float(d)} for i, d in best.items()]
