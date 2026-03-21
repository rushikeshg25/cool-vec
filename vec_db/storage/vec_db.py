import os
import numpy as np
from pathlib import Path
from typing import List, Optional, Tuple
from .vec_store import VecStore
from .hnsw_index import HNSWIndex

class VecDB:
    """High-level orchestrator: embedder + VecStore + HNSW index."""

    def __init__(
        self,
        db_path: str,
        dim: int = 3072,
        capacity: int = 1_000_000,
        space: str = "cosine",
    ):
        self.db_path = Path(db_path)
        self.db_path.mkdir(parents=True, exist_ok=True)
        self.dim = dim

        # Binary vector store
        self.store = VecStore(
            path=str(self.db_path / "vectors.bin"),
            dim=dim,
            capacity=capacity,
        )

        # HNSW index
        self.hnsw = HNSWIndex(dim=dim, capacity=capacity, space=space)
        index_path = str(self.db_path / "hnsw.index")
        if os.path.exists(index_path):
            self.hnsw.load(index_path)

    def add(self, vec: List[float]) -> int:
        idx = self.store.add(vec)
        self.hnsw.add(np.array(vec, dtype=np.float32), idx)
        self._save_index()
        return idx

    def get(self, id: int) -> np.ndarray:
        return self.store.get(id)

    def get_batch(self, ids: List[int]) -> np.ndarray:
        return self.store.get_batch(ids)

    def search(self, query_vec: List[float], k: int = 5) -> List[dict]:
        ids, distances = self.hnsw.search(np.array(query_vec, dtype=np.float32), k=k)
        return [
            {"id": int(i), "distance": float(d)}
            for i, d in zip(ids, distances)
        ]

    def _save_index(self):
        self.hnsw.save(str(self.db_path / "hnsw.index"))

    def close(self):
        self.store.close()

    @property
    def count(self) -> int:
        return len(self.store)

    def __len__(self):
        return self.count

    def __del__(self):
        self.close()
