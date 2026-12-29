"""HNSW index wrapper using hnswlib."""
from pathlib import Path
from typing import Tuple

import hnswlib
import numpy as np

class HNSWIndex:
    """Thin wrapper around hnswlib for approximate nearest-neighbour search."""

    def __init__(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        self,
        dim: int = 3072,
        capacity: int = 1_000_000,
        space: str = "cosine",
        m: int = 32,
        ef_construction: int = 200,
        ef: int = 50,
    ):
        """Initialize the HNSW index."""
        self.dim = dim
        self.capacity = capacity
        self.space = space

        self.index = hnswlib.Index(space=space, dim=dim)
        self.index.init_index(max_elements=capacity, M=m, ef_construction=ef_construction)
        self.retired = 0
        self.set_ef(ef)

    def set_ef(self, ef):
        """Apply a search breadth to both the live index and future reloads."""
        self.index.set_ef(ef)
        self.ef = ef

    def add(self, vec: np.ndarray, idx: int):
        """Add a single vector with its associated index to the HNSW index."""
        v = np.ascontiguousarray(vec, dtype=np.float32).reshape(1, -1)
        self.index.add_items(v, np.array([idx]))

    def add_batch(self, vecs: np.ndarray, ids: np.ndarray):
        """Add a batch of vectors and their indices to the HNSW index."""
        self.index.add_items(np.ascontiguousarray(vecs, dtype=np.float32), ids)

    def search(self, query_vec: np.ndarray, k: int = 5) -> Tuple[np.ndarray, np.ndarray]:
        """Perform a nearest-neighbor search for a query vector."""
        q = np.ascontiguousarray(query_vec, dtype=np.float32).reshape(1, -1)
        ids, distances = self.index.knn_query(q, k=min(k, len(self)))
        return ids[0], distances[0]

    def retire(self, idx):
        """Remove a label without recycling its physical slot."""
        self.index.mark_deleted(idx)
        self.retired += 1

    def save(self, path: str):
        """Save the HNSW index to a file."""
        self.index.save_index(str(path))

    def load(self, path: str):
        """Load the HNSW index from a file."""
        p = Path(path)
        if not p.exists():
            return
        restored = hnswlib.Index(space=self.space, dim=self.dim)
        restored.load_index(str(path), max_elements=self.capacity)
        restored.set_ef(self.ef)
        self.index = restored
        self.retired = 0

    def __len__(self):
        """Return the number of elements in the HNSW index."""
        return self.index.get_current_count() - self.retired
