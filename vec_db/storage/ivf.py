"""IVF-Flat stores posting lists and scores original rows at query time."""
import numpy as np

from .clusters import assign, blocks, squared, train, training_rows


def adaptive_probes(distances):
    """Use more lists when the nearest center is no closer than a typical one."""
    # Squared distances keep this ratio independent of the vector scale.
    median = np.median(distances)
    ambiguity = distances.min() / median if median else 1.0
    return min(len(distances), max(2, int(np.ceil(len(distances) * ambiguity / 2))))


class InvertedFile:
    """One in-memory snapshot of live labels, grouped by nearest centroid."""

    kind = "ivf"

    @property
    def nbytes(self):
        """Resident centroid and posting array payloads."""
        return self.centers.nbytes + sum(group.nbytes for group in self.postings)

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
        # A surviving list must not pin a much larger, mostly retired label buffer.
        result.postings = [group.copy() for group in np.split(labels, sizes.cumsum()[:-1])]
        return result

    def __init__(self, store, ids, metric, nlist):
        self.centers = train(training_rows(store, ids, metric), nlist)
        self.postings = self._assign(store, ids, metric)

    def _assign(self, store, ids, metric):
        postings = [[] for _ in self.centers]
        for block, rows in blocks(store, ids, metric):
            for idx, label in zip(block, assign(rows, self.centers)):
                postings[label].append(idx)
        return [np.asarray(group, dtype=np.int64) for group in postings]

    def updated(self, store, added, removed, metric):
        """Assign only new rows. Keep the learned partition fixed until retraining."""
        result = type(self).__new__(type(self))
        result.centers = self.centers
        result.postings = []
        for old, new in zip(self.postings, self._assign(store, added, metric)):
            if removed:
                old = old[~np.isin(old, removed)]
            result.postings.append(np.concatenate((old, new)) if len(new) else old)
        return result

    def candidates(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, point, k, nprobe, eligible, profile
    ):
        """Widen sparse probes until at least k allowed rows or all lists are exhausted."""
        allowed = set(eligible) if eligible is not None else None
        groups = []
        count = 0
        distances = squared(self.centers, point)
        order = np.argsort(distances, kind="stable")
        if nprobe == "auto":
            nprobe = adaptive_probes(distances)
        probes = 0
        for probes, label in enumerate(order, 1):
            group = self.postings[label]
            if allowed is not None:
                if not allowed:
                    continue
                mask = np.fromiter((i in allowed for i in group), dtype=bool, count=len(group))
                group = group[mask]
            groups.append(group)
            count += len(group)
            if probes >= nprobe and count >= k:
                break
        if profile is not None:
            profile.update(lists=len(order), probed=probes, candidates=count)
        return np.concatenate(groups) if groups else np.empty(0, dtype=np.int64)
