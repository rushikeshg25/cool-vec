"""IVF-Flat stores posting lists and scores original rows at query time."""
import numpy as np

from .clusters import assign, blocks, squared, train, training_rows


class InvertedFile:
    """One in-memory snapshot of live labels, grouped by nearest centroid."""

    kind = "ivf"

    def arrays(self):
        """Store the lists as a single array with per-cluster sizes."""
        return {"centers": self.centers, "sizes": np.array(list(map(len, self.postings))),
                "labels": np.concatenate(self.postings)}

    @classmethod
    def restore(cls, arrays, ids, _metric, stamp):
        """Validate centroids, list boundaries and all visible labels."""
        dim = stamp["dim"]
        centers, sizes, labels = arrays["centers"], arrays["sizes"], arrays["labels"]
        if (centers.dtype != np.float64 or centers.shape != (len(sizes), dim)
                or not 0 < len(sizes) <= stamp["settings"][0] or not np.isfinite(centers).all()):
            raise ValueError("Invalid IVF centers")
        if (sizes.shape != (len(centers),) or sizes.dtype != np.int64
                or (sizes < 0).any() or (sizes > len(ids)).any() or sizes.sum() != len(ids)):
            raise ValueError("Invalid IVF list lengths")
        if labels.dtype != np.int64 or not np.array_equal(np.sort(labels), ids):
            raise ValueError("Invalid IVF postings")
        result = cls.__new__(cls)
        result.centers = centers
        result.postings = np.split(labels, sizes.cumsum()[:-1])
        return result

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
