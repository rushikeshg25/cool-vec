"""Pairwise distances with float64 accumulation."""
import numpy as np

from .types import DistanceMetric


def dot(a, b):
    """Return the inner product."""
    return float(np.dot(np.asarray(a, dtype=float), np.asarray(b, dtype=float)))


def norm(a):
    """Return the Euclidean norm."""
    return float(np.linalg.norm(np.asarray(a, dtype=float)))


def get_distance(vec1, vec2, metric: DistanceMetric) -> float:
    """Return a lower-is-closer distance for two finite vectors."""
    left, right = np.asarray(vec1, dtype=float), np.asarray(vec2, dtype=float)
    if left.ndim != 1 or not left.size or left.shape != right.shape:
        raise ValueError("Distance requires equal nonempty dimensions")
    if not np.isfinite(left).all() or not np.isfinite(right).all():
        raise ValueError("Distance requires finite components")
    if metric == DistanceMetric.EUCLIDEAN:
        return norm(left - right)
    if metric == DistanceMetric.DOT_PRODUCT:
        return -dot(left, right)
    if metric == DistanceMetric.COSINE:
        scale = norm(left) * norm(right)
        if not scale:
            raise ValueError("Cosine distance requires nonzero vectors")
        return 1 - dot(left, right) / scale
    raise ValueError(f"Unknown distance metric: {metric}")
