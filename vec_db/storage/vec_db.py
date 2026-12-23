"""High-level Vector database orchestrator."""
import json
import math
import os
from pathlib import Path
from typing import List

import numpy as np

from ..types import DistanceMetric
from .wal import Journal
from .files import write_json
from .exact import top_k
from .hnsw_index import HNSWIndex
from .vec_store import VecStore, serialized, validate_vector

class VecDB:  # pylint: disable=too-many-instance-attributes
    """High-level orchestrator: embedder + VecStore + HNSW index."""

    def __init__(  # pylint: disable=too-many-arguments
        self,
        db_path: str,
        dim: int = 3072,
        capacity: int = 1_000_000,
        space: str = "cosine",
        *, identity=None,
    ):
        """Initialize the VecDB instance."""
        self.db_path = Path(db_path)
        self.db_path.mkdir(parents=True, exist_ok=True)
        self.dim = dim

        # Binary vector store
        self.store = VecStore(
            path=str(self.db_path / "vectors.bin"),
            dim=dim,
            capacity=capacity,
        )

        self.owner = self.store.owner
        self.lock = self.store.lock
        self.closed = False

        self.uncommitted = set()
        try:
            self._check_identity(identity)
        except Exception:
            self.close()
            raise

        markers = self.db_path / "deleted.json"
        self.deleted = set(json.loads(markers.read_text("utf8"))) if markers.exists() else set()
        if any(i < 0 or i >= self.count for i in self.deleted):
            raise ValueError("Invalid deletion marker")

        self.wal = Journal(self.db_path, self.store, self.deleted)
        # HNSW index
        self.hnsw = HNSWIndex(dim=dim, capacity=capacity, space=space)
        index_path = str(self.db_path / "hnsw.index")
        if os.path.exists(index_path):
            self.hnsw.load(index_path)
            if len(self.hnsw) > self.count:
                self.close()
                raise ValueError("Index ahead of vector count; inspect before appending")

        for idx in range(len(self.hnsw), self.count):
            self.hnsw.add(self.store.get(idx), idx)

    def _check_identity(self, identity):
        path = self.db_path / "embedding.json"
        if path.exists():
            if json.loads(path.read_text("utf8")) != identity:
                raise ValueError("Embedding identity mismatch")
        elif identity is not None:
            if self.count or identity["dimension"] != self.dim:
                raise ValueError("Unknown or incompatible embedding identity")
            write_json(path, identity)

    @serialized
    def add(self, vec: List[float]) -> int:
        """Add a vector to the database and update the HNSW index."""
        return self._append(vec, -1)

    @serialized
    def replace(self, idx, vec):
        """Replace an embedded record and return its new physical ID."""
        self.get(idx)
        return self._append(vec, idx)

    def _append(self, vec, retired):
        if self.count >= self.store.capacity:
            raise RuntimeError("Vector store is full")
        vec = validate_vector(vec, self.dim, self.hnsw.space == "cosine").copy()
        try:
            self.wal.append(self.count, retired, vec)
            idx = self.store.add(vec)
        except Exception:
            self.close()
            raise
        if retired >= 0:
            self.deleted.add(retired)
        self.hnsw.add(vec, idx)
        self._save_index()
        return idx

    @serialized
    def delete(self, idx):
        """Persist a logical deletion without reusing the row number."""
        self.get(idx)
        try:
            self.wal.append(-1, idx, None)
        except Exception:
            self.close()
            raise
        self.deleted.add(idx)

    @serialized
    def get(self, idx: int) -> np.ndarray:
        """Retrieve a vector by its index."""
        if idx in self.deleted or idx in self.uncommitted:
            raise IndexError("Vector deleted")
        return self.store.get(idx)

    @serialized
    def get_batch(self, ids: List[int]) -> np.ndarray:
        """Retrieve a batch of vectors by their indices."""
        if self.deleted.intersection(ids) or self.uncommitted.intersection(ids):
            raise IndexError("Vector deleted")
        return self.store.get_batch(ids)

    @serialized
    def search(self, query_vec: List[float], k: int = 5) -> List[dict]:
        """Search for the k nearest neighbors of a query vector."""
        if not isinstance(k, int) or k < 1:
            raise ValueError("k must be positive")
        if self.deleted or self.uncommitted:
            return self.exact(query_vec, k)
        space = self.hnsw.space
        query = validate_vector(query_vec, self.dim, space == "cosine")
        ids, distances = self.hnsw.search(query, k=k)
        if space == "l2":
            distances = map(math.sqrt, distances)
        elif space == "ip":
            distances = distances - 1
        return [
            {"id": int(i), "distance": float(d)}
            for i, d in zip(ids, distances)
        ]

    @serialized
    def exact(  # pylint: disable=too-many-arguments
        self, query, k=5, eligible=None, *, exclude=None, metric=None, block_size=512
    ):
        """Rank unique eligible IDs by distance then row ID, excluding self if supplied."""
        if metric is None:
            metric = {"cosine": DistanceMetric.COSINE, "l2": DistanceMetric.EUCLIDEAN,
                      "ip": DistanceMetric.DOT_PRODUCT}[self.hnsw.space]
        ids = range(self.count) if eligible is None else eligible
        candidates = (i for i in ids if i != exclude
                      and i not in self.deleted and i not in self.uncommitted)
        return top_k(self.store, query, k, candidates, metric=metric, block_size=block_size)

    def _save_index(self):
        """Save the HNSW index to disk."""
        self.hnsw.save(str(self.db_path / "hnsw.index"))

    def close(self):
        """Close the storage resources."""
        if hasattr(self, "store"):
            with self.lock:
                self.closed = True
                self.store.close()

    @property
    def count(self) -> int:
        """Return the current number of vectors in the database."""
        return len(self.store)

    def __len__(self):
        """Return the current number of vectors in the database."""
        return self.count

    def __del__(self):
        """Ensure the resources are closed on deletion."""
        self.close()
