"""Bounded top-k selection for index blocks containing unique integer labels."""
import numpy as np


def _select(ids, distances, k):
    """Keep the closest k, resolving all ties at the cutoff by row number."""
    if len(ids) <= k:
        return ids, distances
    cutoff = np.partition(distances, k - 1)[k - 1]
    near = np.flatnonzero(distances < cutoff)
    tied = np.flatnonzero(distances == cutoff)
    remaining = k - len(near)
    if len(tied) > remaining:
        tied = tied[np.argpartition(ids[tied], remaining - 1)[:remaining]]
    keep = np.concatenate((near, tied))
    return ids[keep], distances[keep]


def ranked(blocks, k):
    """Limit intermediate rankings to a block and k survivors. Sort the winners once."""
    ids = np.empty(0, dtype=np.int64)
    distances = np.empty(0, dtype=float)
    for labels, scores in blocks:
        if labels.size == 0:
            continue
        ids, distances = _select(np.concatenate((ids, labels)),
                                 np.concatenate((distances, scores)), k)
    order = np.lexsort((ids, distances))
    return [{"id": int(ids[i]), "distance": float(distances[i])} for i in order]
