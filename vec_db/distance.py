"""Pairwise distances with float64 accumulation."""
import numpy as np

from .binary import BinaryMetric, binary_distance
from .types import DistanceMetric


def dot(a, b):
    """Return the inner product."""
    return float(np.dot(np.asarray(a, dtype=float), np.asarray(b, dtype=float)))


def norm(a):
    """Return the Euclidean norm."""
    return float(np.linalg.norm(np.asarray(a, dtype=float)))


def weight_scale(metric, weights, dim):
    """Validate once before scanning and return the multipliers for weighted L2."""
    if weights is None:
        return None
    if metric not in (DistanceMetric.WEIGHTED_EUCLIDEAN, DistanceMetric.EUCLIDEAN):
        raise ValueError("Weights require Euclidean distance")
    values = np.asarray(weights)
    if values.shape != (dim,) or values.dtype.kind not in "iuf":
        raise ValueError("Expected one numeric weight per dimension")
    values = values.astype(float)
    if not np.isfinite(values).all() or (values < 0).any() or not values.any():
        raise ValueError("Use finite nonnegative weights with at least one positive weight")
    return np.sqrt(values)


def get_distance(vec1, vec2, metric: DistanceMetric | BinaryMetric, *, weights=None) -> float:
    """Return a lower-is-closer distance for two finite vectors."""
    if isinstance(metric, BinaryMetric):
        if weights is not None:
            raise ValueError("Binary metrics do not use weights")
        return binary_distance(vec1, vec2, metric)
    left, right = np.asarray(vec1, dtype=float), np.asarray(vec2, dtype=float)
    if left.ndim != 1 or not left.size or left.shape != right.shape:
        raise ValueError("Distance requires equal nonempty dimensions")
    if not np.isfinite(left).all() or not np.isfinite(right).all():
        raise ValueError("Distance requires finite components")
    scale = weight_scale(metric, weights, len(left))
    if scale is not None:
        return float(np.hypot.reduce((left - right) * scale))
    if metric == DistanceMetric.MANHATTAN:
        return float(np.abs(left - right).sum())
    if metric in (DistanceMetric.EUCLIDEAN, DistanceMetric.WEIGHTED_EUCLIDEAN):
        return norm(left - right)
    if metric == DistanceMetric.DOT_PRODUCT:
        return -dot(left, right)
    if metric == DistanceMetric.COSINE:
        return float(cosine_distances(left[None, :], right)[0])
    raise ValueError(f"Unknown distance metric: {metric}")


def cosine_distances(rows, query):
    """Use half the squared chord near zero to avoid cancellation."""
    norms = np.linalg.norm(rows, axis=1)
    length = norm(query)
    if not length or (norms == 0).any():
        raise ValueError("Cosine distance requires nonzero vectors")
    result = np.clip(1 - (rows @ query) / (norms * length), 0, 2)
    near = (result < 1e-8) | (result > 2 - 1e-8)
    if near.any():
        selected = rows[near]
        delta = selected / norms[near, None] - query / length
        # Products of two stored float32 components are exact in float64.
        pivot = np.argmax(np.abs(query))
        parallel = (selected * query[pivot] == selected[:, pivot, None] * query).all(axis=1)
        chord = np.sum(delta**2, axis=1) / 2
        chord[parallel] = np.where(result[near][parallel] < 1, 0, 2)
        result[near] = np.clip(chord, 0, 2)
    return result
