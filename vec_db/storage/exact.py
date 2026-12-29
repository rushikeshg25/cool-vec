"""Exact search independent of the graph."""
from itertools import batched

import numpy as np

from ..distance import cosine_distances, weight_scale
from ..types import DistanceMetric
from .ranking import ranked
from .vec_store import validate_vector


def check_k(k):
    """Validate the result count before scanning rows or calling a native index."""
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError("k must be a positive integer")


def scores(rows, query, metric, scale=None):
    """Compute one block in double precision."""
    if scale is not None:
        return np.hypot.reduce((rows - query) * scale, axis=1)
    if metric == DistanceMetric.DOT_PRODUCT:
        return -(rows @ query)
    if metric == DistanceMetric.MANHATTAN:
        return np.abs(rows - query).sum(axis=1)
    if metric in (DistanceMetric.EUCLIDEAN, DistanceMetric.WEIGHTED_EUCLIDEAN):
        return np.linalg.norm(rows - query, axis=1)
    if metric != DistanceMetric.COSINE:
        raise ValueError("Unknown distance metric")
    return cosine_distances(rows, query)


def rank_postings(store, query, k, ids, metric):
    """Score unique, live IVF labels under the caller's shared database lock."""
    point = validate_vector(query, store.dim, metric == DistanceMetric.COSINE).astype(float)
    size = min(4096, max(1, 1_048_576 // store.dim))

    def blocks():
        for start in range(0, len(ids), size):
            labels = ids[start:start + size]
            rows = store.get_batch(labels).astype(float)
            yield labels, scores(rows, point, metric)

    return ranked(blocks(), k)


def top_k(  # pylint: disable=too-many-arguments
    store, query, k, candidates, *, metric, block_size, weights=None
):
    """Scan unique eligible IDs, retaining at most one block plus k scores."""
    check_k(k)
    if block_size < 1:
        raise ValueError("block_size must be positive")
    query = validate_vector(query, store.dim, metric == DistanceMetric.COSINE)
    query = query.astype(np.float64)
    scale = weight_scale(metric, weights, store.dim)
    best = {}
    for ids in batched(candidates, block_size):
        rows = store.get_batch(list(ids)).astype(np.float64)
        distances = scores(rows, query, metric, scale)
        best.update(zip(ids, distances))
        best = dict(sorted(best.items(), key=lambda pair: (pair[1], pair[0]))[:k])
    return [{"id": int(i), "distance": float(d)} for i, d in best.items()]
