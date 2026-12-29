"""Product quantization with byte codes and asymmetric lookup distances."""
import numpy as np

from ..types import DistanceMetric
from .clusters import assign, blocks, query_point, squared, train, training_rows
from .exact import check_k


class ProductIndex:
    """A detached snapshot. No reference to the database or full vectors is retained."""

    kind = "pq"

    def arrays(self):
        """Only numeric arrays are persisted."""
        books = {f"book{i}": book for i, book in enumerate(self._books)}
        return {"ids": self._ids, "codes": self._codes, **books}

    @classmethod
    def restore(cls, arrays, ids, metric, stamp):
        """Check every subspace and code before permitting table lookups."""
        parts, levels = stamp["settings"]
        dim = stamp["dim"]
        result = cls.__new__(cls)
        result._dim, result._metric = dim, metric
        result._ids, result._codes = arrays["ids"], arrays["codes"]
        if (result._ids.dtype != np.int64 or not np.array_equal(result._ids, ids)
                or result._codes.dtype != np.uint8 or result._codes.shape != (len(ids), parts)):
            raise ValueError("Invalid PQ labels or codes")
        result._books = []
        for i in range(parts):
            book = arrays[f"book{i}"]
            width = dim // parts + (i < dim % parts)
            if (book.dtype != np.float32 or book.shape != (len(book), width)
                    or not 0 < len(book) <= levels or not np.isfinite(book).all()
                    or result._codes[:, i].max() >= len(book)):
                raise ValueError("Invalid PQ subspace")
            result._books.append(book)
        return result

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self, store, ids, metric, parts, levels
    ):
        self._metric = metric
        self._dim = store.dim
        self._ids = np.asarray(ids, dtype=np.int64)
        sample = training_rows(store, ids, metric)
        self._books = [train(chunk, levels).astype("f")
                       for chunk in np.array_split(sample, parts, axis=1)]
        self._codes = np.empty((len(ids), parts), dtype=np.uint8)
        start = 0
        for block, rows in blocks(store, ids, metric):
            for col, chunk in enumerate(np.array_split(rows, parts, axis=1)):
                self._codes[start:start+len(block), col] = assign(chunk, self._books[col])
            start += len(block)

    def stats(self):
        """Count actual array payloads, including IDs separately from vector data."""
        return {"rows": len(self._ids), "parts": len(self._books),
                "raw_bytes": self._dim * len(self._ids) * 4,
                "code_bytes": self._codes.nbytes, "id_bytes": self._ids.nbytes,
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
        for column, (distances, lengths) in zip(codes.T, tables):
            sums += distances[column]
            if lengths is not None:
                norms += lengths[column]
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
        best = []
        for start in range(0, len(self._ids), 4096):
            ids = self._ids[start:start+4096]
            codes = self._codes[start:start+4096]
            if allowed is not None:
                mask = np.fromiter((i in allowed for i in ids), dtype=bool, count=len(ids))
                ids, codes = ids[mask], codes[mask]
            scores = self._scores(codes, tables)
            order = np.lexsort((ids, scores))[:k]
            best.extend((float(scores[i]), int(ids[i])) for i in order)
            best = sorted(best)[:k]
        return [{"id": idx, "distance": score} for score, idx in best]
