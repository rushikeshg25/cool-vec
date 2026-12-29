"""Packed binary vectors with exact Hamming and Jaccard retrieval."""
from enum import Enum
from heapq import nsmallest
from pathlib import Path
import sqlite3

import numpy as np


class BinaryMetric(str, Enum):
    """Distances for equal-length bit vectors."""
    HAMMING = "hamming"
    JACCARD = "jaccard"


def pack(bits, dim):
    """Pack bits from left to right and zero-pad the final byte."""
    values = np.asarray(bits)
    if (not dim or values.shape != (dim,) or values.dtype.kind not in "biu"
            or ((values != 0) & (values != 1)).any()):
        raise ValueError(f"Expected {dim} binary digits")
    return np.packbits(values).tobytes()


def unpack(data, dim):
    """Validate the declared length and discard padding."""
    if not dim or len(data) != (dim+7)//8 or data[-1] & ((1 << (-dim % 8)) - 1):
        raise ValueError("Invalid packed vector")
    return np.unpackbits(np.frombuffer(data, dtype=np.uint8), count=dim).tolist()


def _distance(left, right, metric):
    different = (left ^ right).bit_count()
    if metric == BinaryMetric.HAMMING:
        return different
    union = (left | right).bit_count()
    return different / union if union else 0.0


def binary_distance(left, right, metric=BinaryMetric.HAMMING):
    """Count mismatches or divide them by the number of active positions."""
    if np.ndim(left) != 1:
        raise ValueError("Expected a bit vector")
    dim = len(left)
    return _distance(int.from_bytes(pack(left, dim)), int.from_bytes(pack(right, dim)),
                     BinaryMetric(metric))


def nearest(query, rows, k, metric):
    """Scan packed pairs of ID and bytes, retaining at most k results."""
    if isinstance(k, bool) or not isinstance(k, int) or k < 1:
        raise ValueError("Expected positive k")
    metric = BinaryMetric(metric)
    point = int.from_bytes(query)
    scores = ((_distance(point, int.from_bytes(data), metric), idx) for idx, data in rows)
    return [{"id": idx, "distance": score} for score, idx in nsmallest(k, scores)]


class BinaryDB:
    """A standalone SQLite store for fixed-width packed rows with stable integer IDs."""

    def __init__(self, directory, dim):
        if isinstance(dim, bool) or not isinstance(dim, int) or not 1 <= dim <= 65536:
            raise ValueError("Expected 1 to 65536 bits")
        self.dim = dim
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        self._sql = sqlite3.connect(path / "binary.db")
        try:
            with self._sql as sql:
                sql.execute("CREATE TABLE IF NOT EXISTS config (id INTEGER PRIMARY KEY, dim INT)")
                sql.execute("INSERT OR IGNORE INTO config VALUES (1, ?)", (dim,))
                if sql.execute("SELECT dim FROM config WHERE id=1").fetchone() != (dim,):
                    raise ValueError("Binary dimension mismatch")
                sql.execute("CREATE TABLE IF NOT EXISTS bits ("
                            "id INTEGER PRIMARY KEY AUTOINCREMENT, data BLOB NOT NULL)")
        except BaseException:
            self.close()
            raise

    def add(self, bits):
        """Append a vector and return a stable zero-based label."""
        return self.add_batch([bits])[0]

    def add_batch(self, rows):
        """Insert the entire group atomically."""
        with self._sql as sql:
            return [sql.execute("INSERT INTO bits(data) VALUES (?)",
                                (pack(row, self.dim),)).lastrowid - 1 for row in rows]

    @staticmethod
    def _key(idx):
        if isinstance(idx, bool) or not isinstance(idx, int) or not 0 <= idx < 2**63-1:
            raise IndexError("Invalid binary ID")
        return idx + 1

    def get(self, idx):
        """Return unpacked digits without the trailing padding."""
        row = self._sql.execute("SELECT data FROM bits WHERE id=?", (self._key(idx),)).fetchone()
        if row is None:
            raise IndexError("Unknown binary ID")
        return unpack(row[0], self.dim)

    def delete(self, idx):
        """Delete a vector without recycling its label."""
        with self._sql as sql:
            if not sql.execute("DELETE FROM bits WHERE id=?", (self._key(idx),)).rowcount:
                raise IndexError("Unknown binary ID")

    def search(self, query, k=5, *, metric=BinaryMetric.HAMMING, eligible=None):
        """Return eligible labels by distance and then ID."""
        allowed = None if eligible is None else set(eligible)
        rows = self._sql.execute("SELECT id-1, data FROM bits")
        return nearest(pack(query, self.dim),
                       ((i, data) for i, data in rows if allowed is None or i in allowed),
                       k, metric)

    def close(self):
        """Close this connection."""
        self._sql.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()
