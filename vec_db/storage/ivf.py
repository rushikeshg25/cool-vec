"""IVF-Flat stores posting lists and scores original rows at query time."""
import numpy as np

from .clusters import assign, blocks, squared, train, training_rows


class InvertedFile:  # pylint: disable=too-few-public-methods
    """One in-memory snapshot of live labels, grouped by nearest centroid."""

    def __init__(self, store, ids, metric, nlist):
        self.centers = train(training_rows(store, ids, metric), nlist)
        postings = [[] for _ in self.centers]
        for block, rows in blocks(store, ids, metric):
            for idx, label in zip(block, assign(rows, self.centers)):
                postings[label].append(idx)
        self.postings = [np.asarray(group, dtype=np.int64) for group in postings]

    def candidates(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, point, k, nprobe, eligible, profile
    ):
        """Widen sparse probes until at least k allowed rows or all lists are exhausted."""
        allowed = set(eligible) if eligible is not None else None
        ids = []
        order = np.argsort(squared(self.centers, point), kind="stable")
        probes = 0
        for probes, label in enumerate(order, 1):
            ids.extend(int(i) for i in self.postings[label] if allowed is None or i in allowed)
            if probes >= nprobe and len(ids) >= k:
                break
        if profile is not None:
            profile.update(lists=len(order), probed=probes, candidates=len(ids))
        return ids
