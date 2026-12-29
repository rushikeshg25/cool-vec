"""Deterministic, bounded-memory training for secondary vector indexes."""
from itertools import batched

import numpy as np

from ..types import DistanceMetric
from .vec_store import validate_vector


def positive(value, maximum, name):
    """Guard allocations and reject boolean sizes."""
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise ValueError(f"{name} must be an integer from 1 to {maximum}")


def coordinates(rows, metric):
    """Map cosine to Euclidean geometry on unit vectors."""
    data = np.asarray(rows, dtype=np.float64)
    if metric == DistanceMetric.COSINE:
        length = np.linalg.norm(data, axis=-1, keepdims=True)
        if (length == 0).any():
            raise ValueError("Cosine indexing requires nonzero vectors")
        return data / length
    if metric != DistanceMetric.EUCLIDEAN:
        raise ValueError("Use cosine or Euclidean distance for this index")
    return data


def query_point(vector, dim, metric):
    """Validate a query even for an empty index."""
    return coordinates(validate_vector(vector, dim, metric == DistanceMetric.COSINE), metric)


def squared(rows, center):
    """Squared distance without constructing a rows by centers by dimensions array."""
    delta = rows - center
    return np.einsum("ij,ij->i", delta, delta)


def assign(rows, centers):
    """Return closest center IDs using linear scratch space."""
    labels = np.zeros(len(rows), dtype=np.int32)
    best = np.full(len(rows), np.inf)
    for label, center in enumerate(centers):
        distances = squared(rows, center)
        closer = distances < best
        labels[closer] = label
        best[closer] = distances[closer]
    return labels


def train(sample, count, *, seed=None):
    """Use farthest-first initialization or a reproducible k-means++ restart."""
    rng = np.random.default_rng(seed) if seed is not None else None
    centers = [sample[0 if rng is None else rng.integers(len(sample))]]
    nearest = np.full(len(sample), np.inf)
    for _ in range(1, min(count, len(sample))):
        nearest = np.minimum(nearest, squared(sample, centers[-1]))
        if not nearest.any():
            break
        choice = (np.argmax(nearest) if rng is None else
                  rng.choice(len(sample), p=nearest / nearest.sum()))
        centers.append(sample[choice])
    centers = np.array(centers)
    previous = None
    for _ in range(10 if rng is None else 20):
        labels = assign(sample, centers)
        if np.array_equal(labels, previous):
            break
        for index in np.unique(labels):
            centers[index] = sample[labels == index].mean(axis=0)
        previous = labels
    return centers


def training_rows(store, ids, metric):
    """Sample live IDs deterministically, limiting both rows and values."""
    size = min(len(ids), 4096, max(1, 1_048_576 // store.dim))
    sample = np.random.default_rng(42).choice(ids, size, replace=False)
    return coordinates(store.get_batch(sample.tolist()), metric)


def blocks(store, ids, metric):
    """Stream assignments from the authoritative vectors."""
    size = min(512, max(1, 1_048_576 // store.dim))
    for block in batched(ids, size):
        yield block, coordinates(store.get_batch(list(block)), metric)
