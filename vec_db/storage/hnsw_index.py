import hnswlib
import numpy as np
from pathlib import Path
from typing import Tuple, List, Optional

class HNSWIndex:
    """Thin wrapper around hnswlib for approximate nearest-neighbour search."""

    def __init__(
        self,
        dim: int = 3072,
        capacity: int = 1_000_000,
        space: str = "cosine",
        m: int = 32,
        ef_construction: int = 200,
        ef: int = 50,
    ):
        self.dim = dim
        self.capacity = capacity
        self.space = space

        self.index = hnswlib.Index(space=space, dim=dim)
        self.index.init_index(max_elements=capacity, M=m, ef_construction=ef_construction)
        self.index.set_ef(ef)

    def add(self, vec: np.ndarray, id: int):
        v = np.array(vec, dtype=np.float32).reshape(1, -1)
        self.index.add_items(v, np.array([id]))

    def add_batch(self, vecs: np.ndarray, ids: np.ndarray):
        self.index.add_items(vecs.astype(np.float32), ids)

    def search(self, query_vec: np.ndarray, k: int = 5) -> Tuple[np.ndarray, np.ndarray]:
        q = np.array(query_vec, dtype=np.float32).reshape(1, -1)
        ids, distances = self.index.knn_query(q, k=min(k, self.index.get_current_count()))
        return ids[0], distances[0]

    def save(self, path: str):
        self.index.save_index(str(path))

    def load(self, path: str):
        p = Path(path)
        if not p.exists():
            return
        self.index.load_index(str(path), max_elements=self.capacity)

    def __len__(self):
        return self.index.get_current_count()
