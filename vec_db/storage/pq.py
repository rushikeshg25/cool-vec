"""Product quantization with byte codes and asymmetric lookup distances."""
from copy import copy

import numpy as np

from ..types import DistanceMetric
from .clusters import assign, blocks, query_point, squared, train, training_rows
from .exact import check_k
from .ranking import ranked


def _codebook(sample, levels, refine):
    book = train(sample, levels).astype("f")
    if not refine or len(book) == len(sample) or len(book) == 1:
        return book

    def error(centers):
        labels = assign(sample, centers)
        return squared(sample, centers[labels]).sum()

    alternative = train(sample, levels, seed=42).astype("f")
    return min((book, alternative), key=error)


def _encode_block(rows, book):
    # For wide codebooks of short vectors, accumulate one coordinate at a time.
    # At most two 512 x 256 float64 buffers, with first-index tie breaking.
    if len(book) < 64 or rows.shape[1] > 8:
        return assign(rows, book)
    distances = np.zeros((len(rows), len(book)))
    delta = np.empty_like(distances)
    for column, centers in zip(rows.T, book.T):
        np.subtract(column[:, None], centers, out=delta)
        np.square(delta, out=delta)
        distances += delta
    return distances.argmin(axis=1)


class ProductIndex:
    """A detached snapshot. No reference to the database or full vectors is retained."""

    kind = "pq"

    def arrays(self):
        """Export independent numeric arrays without exposing shared codebooks."""
        books = {f"book{i}": book.copy() for i, book in enumerate(self._books)}
        labels, codes = zip(*self._chunks)
        return {"ids": np.concatenate(labels), "codes": np.concatenate(codes), **books}

    @classmethod
    def restore(cls, arrays, ids, metric, stamp):
        """Check every subspace and code before permitting table lookups."""
        parts, levels = stamp["settings"][:2]
        dim = stamp["dim"]
        result = cls.__new__(cls)
        result._dim, result._metric = dim, metric
        labels, codes = arrays["ids"], arrays["codes"]
        if (labels.dtype != np.int64 or not np.array_equal(np.sort(labels), ids)
                or codes.dtype != np.uint8 or codes.shape != (len(ids), parts)):
            raise ValueError("Invalid PQ labels or codes")
        result._books = []
        for i in range(parts):
            book = arrays[f"book{i}"]
            width = dim // parts + (i < dim % parts)
            if (book.dtype != np.float32 or book.shape != (len(book), width)
                    or not 0 < len(book) <= levels or not np.isfinite(book).all()
                    or codes[:, i].max() >= len(book)):
                raise ValueError("Invalid PQ subspace")
            result._books.append(book)
        result._chunks = [(labels[i:i+4096].copy(), codes[i:i+4096].copy())
                          for i in range(0, len(ids), 4096)]
        return result

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, store, ids, metric, parts, levels, refine=False
    ):
        self._metric = metric
        self._dim = store.dim
        sample = training_rows(store, ids, metric)
        self._books = [_codebook(chunk, levels, refine)
                       for chunk in np.array_split(sample, parts, axis=1)]
        self._chunks = []
        self._encode(store, ids)

    def _encode(self, store, ids):
        for batch, rows in blocks(store, ids, self._metric):
            labels = np.asarray(batch, dtype=np.int64)
            codes = np.empty((len(batch), len(self._books)), dtype=np.uint8)
            for col, chunk in enumerate(np.array_split(rows, len(self._books), axis=1)):
                codes[:, col] = _encode_block(chunk, self._books[col])
            if self._chunks and len(self._chunks[-1][0]) + len(batch) <= 4096:
                tail, old = self._chunks.pop()
                labels = np.concatenate((tail, labels))
                codes = np.concatenate((old, codes))
            self._chunks.append((labels, codes))

    def updated(self, store, added, removed, _metric):
        """Copy changed blocks only. Detached snapshots retain their visible rows."""
        # A shallow copy shares the read-only books, never the mutable chunk list.
        # pylint: disable=protected-access
        result = copy(self)
        result._chunks = []
        for ids, codes in self._chunks:
            if removed:
                keep = ~np.isin(ids, removed)
                if not keep.all():
                    ids, codes = ids[keep], codes[keep]
            if len(ids):
                result._chunks.append((ids, codes))
        result._encode(store, added)
        return result

    @property
    def nbytes(self):
        """Measure without materializing a second copy of the chunks."""
        stats = self.stats()
        return stats["code_bytes"] + stats["id_bytes"] + stats["book_bytes"]

    def stats(self):
        """Count actual array payloads, including IDs separately from vector data."""
        rows = sum(len(ids) for ids, _ in self._chunks)
        return {"rows": rows, "parts": len(self._books), "raw_bytes": self._dim * rows * 4,
                "code_bytes": rows * len(self._books), "id_bytes": rows * 8,
                "book_bytes": sum(book.nbytes for book in self._books)}

    def _tables(self, point):
        tables = []
        for book, query in zip(self._books, np.array_split(point, len(self._books))):
            centers = book.astype(float)
            if self._metric == DistanceMetric.COSINE:
                tables.append((centers @ query, np.einsum("ij,ij->i", centers, centers)))
            else:
                tables.append((squared(centers, query), None))
        return tables

    def _scores(self, codes, tables):
        sums = np.zeros(len(codes))
        norms = np.zeros(len(codes))
        scratch = np.empty_like(sums)
        for column, (distances, lengths) in zip(codes.T, tables):
            # Encoding and restore validate every byte. Non-raising take writes
            # directly into the reusable buffer instead of buffering each lookup.
            distances.take(column, out=scratch, mode="clip")
            sums += scratch
            if lengths is not None:
                lengths.take(column, out=scratch, mode="clip")
                norms += scratch
        if self._metric == DistanceMetric.COSINE:
            # A reconstructed zero carries no directional information.
            cos = np.divide(sums, np.sqrt(norms), where=norms > 0, out=np.zeros_like(sums))
            return np.clip(1 - cos, 0, 2)
        return np.sqrt(sums)

    def search(self, query, k=5, eligible=None):
        """Scan compressed codes in blocks, returning estimated distances and original IDs."""
        check_k(k)
        tables = self._tables(query_point(query, self._dim, self._metric))
        allowed = set(eligible) if eligible is not None else None

        def blocks_with_scores():
            for ids, codes in self._chunks:
                if allowed is not None:
                    mask = np.fromiter((i in allowed for i in ids), dtype=bool, count=len(ids))
                    if not mask.any():
                        continue
                    ids, codes = ids[mask], codes[mask]
                yield ids, self._scores(codes, tables)

        return ranked(blocks_with_scores(), k)
