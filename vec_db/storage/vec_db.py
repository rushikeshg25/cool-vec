"""High-level Vector database orchestrator."""
import hashlib
import json
import math
import os
from pathlib import Path
from threading import Lock
from time import monotonic, time
from typing import List

import numpy as np

from ..types import DistanceMetric
from .segments import Segments
from .wal import Journal
from .files import publish, write_json
from .exact import check_k, rank_postings, top_k
from .clusters import positive, query_point
from .ivf import InvertedFile
from .pq import ProductIndex
from .secondary import DEFAULT_CACHE_BYTES, Entry, IndexCache, flush, load_or_build
from .hnsw_index import HNSWIndex
from .vec_store import VecStore, reading, serialized, validate_vector

GRAPH_METRICS = {"cosine": DistanceMetric.COSINE, "l2": DistanceMetric.EUCLIDEAN,
                 "ip": DistanceMetric.DOT_PRODUCT}
FLOAT32_EPS = float(np.spacing(np.float32(1)))


def _check_index_settings(settings):
    if settings.keys() - {"m", "ef", "ef_construction"}:
        raise ValueError("Unknown HNSW parameter")
    for name, value in settings.items():
        minimum, maximum = (2, 10000) if name == "m" else (1, 1000000)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"Expected an integer for {name}")
        if not minimum <= value <= maximum:
            raise ValueError(f"Invalid HNSW parameter {name}")


class CapacityError(RuntimeError):
    """The current layout cannot accommodate a write."""


class VecDB:  # pylint: disable=too-many-instance-attributes,too-many-public-methods
    """High-level orchestrator: embedder + VecStore + HNSW index."""

    def __init__(  # pylint: disable=too-many-arguments
        self,
        db_path: str,
        dim: int = 3072,
        capacity: int = 1_000_000,
        space: str | None = None,
        *, identity=None, checkpoint_every=1000, index_settings=None, grow=False,
        adopt_legacy=False, defer_index=False, index_cache_bytes=DEFAULT_CACHE_BYTES,
    ):
        """Initialize the VecDB instance."""
        if space not in (None, "cosine", "ip", "l2"):
            raise ValueError("Unsupported distance metric")
        if not isinstance(checkpoint_every, int) or checkpoint_every < 1:
            raise ValueError("checkpoint_every must be positive")
        self.index_settings = dict(index_settings or {})
        _check_index_settings(self.index_settings)
        self._secondary = IndexCache(index_cache_bytes)
        self.checkpoint_every = checkpoint_every
        self.db_path = Path(db_path)
        self.db_path.mkdir(parents=True, exist_ok=True)
        self.dim = dim

        self._check_layout()
        if grow or (self.db_path / "segments.json").exists():
            self.store = Segments(self.db_path, dim, capacity)
        else:
            self.store = VecStore(self.db_path / "vectors.bin", dim, capacity)

        self.owner = self.store.owner
        self.lock = self.store.lock
        self.closed = False

        self.uncommitted = set()
        self._index_lock = Lock()
        self.hnsw = None
        self.last_rebuild_ms = None
        self._allocation = (None, 0, 0)
        try:
            self._restore(space, identity, adopt_legacy)
            if not defer_index:
                self._initialize_index()
        except Exception:
            self.close()
            raise

    def _check_layout(self):
        primary = self.db_path / "vectors.bin"
        if primary.exists() and not (self.db_path / "wal.json").exists():
            raise ValueError("Missing log commit position. Restore the complete directory")
        if not primary.exists() and any(
                p.name in {"wal.json", "segments.json", "embedding.json", "records.db",
                           "registry.json", "hnsw.index", "hnsw.json"}
                or p.name.startswith(("deleted", "redo-", "part-"))
                for p in self.db_path.iterdir()):
            raise ValueError("Missing primary vector file")

    def _restore(self, space, identity, adopt_legacy):
        bound = (self.db_path / "embedding.json").exists()
        if bound:
            self._check_identity(identity)
        markers = self.db_path / "deleted.json"
        self.deleted = set(json.loads(markers.read_text("utf8"))) if markers.exists() else set()
        if any(i < 0 or i >= self.count for i in self.deleted):
            raise ValueError("Invalid deletion marker")
        self.wal = Journal(self.db_path, self.store, self.deleted,
                           space=space, adopt_legacy=adopt_legacy)
        # An apparently empty store may have committed rows awaiting replay.
        if not bound:
            self._check_identity(identity)

    def _initialize_index(self):
        self.hnsw = self._graph(self.wal.binding["space"])
        if self.count and not self._load_index():
            self._rebuild()
            self._save_index()

    def _graph(self, space):
        settings = self.index_settings.copy()
        if self.hnsw is not None:
            settings["ef"] = self.hnsw.ef
        return HNSWIndex(self.dim, self.store.capacity, space, **settings)

    def _live_ids(self):
        return set(range(self.count)).difference(self.deleted, self.uncommitted)

    def _manifest(self, path):
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        return {"format": 1, "space": self.hnsw.space, "sequence": self.wal.sequence,
                "rows": self.store.fingerprint(), "index": digest,
                "settings": self.index_settings,
                "excluded": sorted(self.deleted | self.uncommitted)}

    def _load_index(self):
        path = self.db_path / "hnsw.index"
        try:
            manifest = json.loads((self.db_path / "hnsw.json").read_text("utf8"))
            # ef controls queries only. The native loader applies it after loading.
            expected = self._manifest(path)
            if isinstance(manifest, dict) and isinstance(manifest.get("settings"), dict):
                manifest["settings"].pop("ef", None)
            expected["settings"] = {k: v for k, v in self.index_settings.items() if k != "ef"}
            if manifest != expected:
                return False
            self.hnsw.load(path)
            return set(self.hnsw.index.get_ids_list()) == self._live_ids()
        except (OSError, ValueError, RuntimeError):
            return False

    def _rebuild(self):
        start = monotonic()
        try:
            graph = self._graph(self.hnsw.space)
            for idx in sorted(self._live_ids()):
                graph.add(self.store.get(idx), idx)
            self.hnsw = graph
            self.last_rebuild_ms = 1000 * (monotonic() - start)
        except Exception:
            # The old graph may still expose retired or uncommitted labels.
            self.close()
            raise

    @serialized
    def quarantine(self, ids):
        """Remove SQL-uncommitted labels before serving requests."""
        if self.hnsw is None:
            self.uncommitted = set(ids)
            self._initialize_index()
        elif ids != self.uncommitted:
            self.uncommitted = set(ids)
            self._rebuild()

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
    def add_batch(self, vectors):
        """Validate first and publish 1 through 128 rows in input order."""
        size = len(vectors)
        if not 1 <= size <= 128 or size * self.dim * 4 > 16 * 1024**2:
            raise ValueError("Expected 1 to 128 rows and at most 16 MiB")
        rows = np.empty((size, self.dim), dtype=np.float32)
        for index, vector in enumerate(vectors):
            rows[index] = validate_vector(vector, self.dim, self.hnsw.space == "cosine")
        self._reserve(size)
        ids = list(range(self.count, self.count + size))
        try:
            self.wal.append_group((idx, -1, row) for idx, row in zip(ids, rows))
            self.store.add_batch(rows)
        except Exception:
            self.close()
            raise
        try:
            self.hnsw.add_batch(rows, np.asarray(ids))
        except Exception:
            self._rebuild()
            raise
        self._maybe_checkpoint()
        return ids

    @serialized
    def replace(self, idx, vec):
        """Replace an embedded record and return its new physical ID."""
        self.get(idx)
        return self._append(vec, int(idx))

    @reading
    def check_capacity(self, size):
        """Reject an impossible write without provisioning or reserving slots."""
        if self.count + size > self.store.capacity and not isinstance(self.store, Segments):
            raise CapacityError("Insufficient vector capacity")

    @reading
    def capacity_info(self):
        """Separate addressable slots from currently searchable records."""
        return {"capacity": self.store.capacity, "remaining": self.store.capacity - self.count,
                "live": self.count - len(self.deleted) - len(self.uncommitted),
                "grow": isinstance(self.store, Segments)}

    @serialized
    def stats(self):
        """Collect aggregate writer statistics without accessing any row contents."""
        segments = len(getattr(self.store, "parts", [self.store]))
        cached, deadline, allocated = self._allocation
        if cached != segments or deadline <= monotonic():
            allocated = sum(p.stat().st_blocks * 512 for p in self.db_path.iterdir()
                            if p.is_file() and not p.is_symlink())
            self._allocation = (segments, monotonic() + 2, allocated)
        snapshot = self.db_path / "hnsw.index"
        marker = self.db_path / f"deleted-{self.wal.base}.json"
        age = max(0, time() - marker.stat().st_mtime) if self.wal.base else None
        return {**self.capacity_info(), "deleted": len(self.deleted),
                "quarantined": len(self.uncommitted), "segments": segments,
                "allocated_bytes": allocated, "index_cache": self._secondary.stats(),
                "index_bytes": snapshot.stat().st_size if snapshot.exists() else 0,
                "checkpoint_age_seconds": age, "checkpoint_sequence": self.wal.base,
                "pending_mutations": self.wal.sequence - self.wal.base,
                "pending_wal_bytes": self.wal.end, "last_rebuild_ms": self.last_rebuild_ms}

    def _reserve(self, size):
        required = self.count + size
        if required <= self.store.capacity:
            return
        self.check_capacity(size)
        try:
            self.store.reserve(required)
            self.hnsw.index.resize_index(self.store.capacity)
            self.hnsw.capacity = self.store.capacity
        except Exception:
            self.close()
            raise

    def _append(self, vec, retired):
        vec = validate_vector(vec, self.dim, self.hnsw.space == "cosine", snapshot=True)
        self._reserve(1)
        try:
            self.wal.append(self.count, retired, vec)
            idx = self.store.add(vec)
        except Exception:
            self.close()
            raise
        if retired >= 0:
            self._retire(retired, (vec, idx))
        else:
            try:
                self.hnsw.add(vec, idx)
            except Exception:
                self._rebuild()
                raise
        self._maybe_checkpoint()
        return idx

    def _retire(self, idx, replacement=None):
        self.deleted.add(idx)
        size = len(self.hnsw) + self.hnsw.retired
        if size <= 16 or (self.hnsw.retired + 1) * 4 >= size:
            self._rebuild()
            return
        try:
            self.hnsw.retire(idx)
            if replacement is not None:
                self.hnsw.add(*replacement)
        except (RuntimeError, ValueError, MemoryError, OSError):
            self._rebuild()

    @serialized
    def delete(self, idx):
        """Persist a logical deletion without reusing the row number."""
        self.get(idx)
        idx = int(idx)
        try:
            self.wal.append(-1, idx, None)
        except Exception:
            self.close()
            raise
        self._retire(idx)
        self._maybe_checkpoint()

    @reading
    def get(self, idx: int) -> np.ndarray:
        """Retrieve a vector by its index."""
        if idx in self.deleted or idx in self.uncommitted:
            raise IndexError("Vector deleted")
        return self.store.get(idx)

    @reading
    def get_batch(self, ids: List[int]) -> np.ndarray:
        """Retrieve a batch of vectors by their indices."""
        ids = list(ids)
        if self.deleted.intersection(ids) or self.uncommitted.intersection(ids):
            raise IndexError("Vector deleted")
        return self.store.get_batch(ids)

    @serialized
    def tune_hnsw(self, queries, *, k=10, target=0.95, efforts=(64, 128, 256, 512, 1024, 2048)):
        """Select the lowest tested ef meeting a held-out recall target on this handle."""
        check_k(k)
        if isinstance(target, bool) or not isinstance(target, (int, float)) or not 0 < target <= 1:
            raise ValueError("Expected target recall in (0, 1]")
        efforts = list(efforts)
        for value in efforts:
            positive(value, 1_000_000, "ef")
        if not efforts or len(self.hnsw) < k:
            raise ValueError("Provide search efforts and at least k live vectors")
        samples = [validate_vector(q, self.dim, self.hnsw.space == "cosine", snapshot=True)
                   for q in queries]
        if not samples:
            raise ValueError("Provide held-out queries")
        truth = [{hit["id"] for hit in self.exact(q, k)} for q in samples]
        scores = {}
        previous = self.hnsw.ef
        try:
            for ef in sorted(set(efforts)):
                self.hnsw.set_ef(ef)
                matches = sum(len(ids.intersection(hit["id"] for hit in self.search(q, k)))
                              for q, ids in zip(samples, truth))
                scores[ef] = matches / (k * len(samples))
                if scores[ef] >= target:
                    return {"ef": ef, "recall": scores, "met_target": True}
        except BaseException:
            self.hnsw.set_ef(previous)
            raise
        self.hnsw.set_ef(previous)
        return {"ef": previous, "recall": scores, "met_target": False}

    @reading
    def search(
        self, query_vec: List[float], k: int = 5, *, metric=None, weights=None
    ) -> List[dict]:
        """Search for the k nearest neighbors of a query vector."""
        check_k(k)
        space = self.hnsw.space
        if weights is not None or metric not in (None, GRAPH_METRICS[space]):
            return self.exact(query_vec, k, metric=metric, weights=weights)
        query = validate_vector(query_vec, self.dim, space == "cosine")
        ids, distances = self.hnsw.search(query, k=k)
        values = np.asarray(distances).tolist()
        if not values:
            return []
        # Float32 can collapse distinct scores. The native inner product is
        # stored as 1 - dot, so converting back can erase small dot products.
        if space == "ip" or len(set(values)) < len(values):
            return self.exact(query, k, map(int, ids))
        if space == "l2":
            if values[0] < np.finfo(np.float32).tiny:
                return self.exact(query, k, map(int, ids))
            values = map(math.sqrt, values)
        else:
            # Allow for rounding accumulated during normalization and summation.
            margin = self.dim * FLOAT32_EPS
            if values[0] <= margin or values[-1] >= 2 - margin:
                return self.exact(query, k, map(int, ids))
        return [{"id": int(i), "distance": d} for i, d in zip(ids, values)]

    @reading
    def exact(  # pylint: disable=too-many-arguments
        self, query, k=5, eligible=None, *, exclude=None, metric=None, block_size=512, weights=None
    ):
        """Rank unique eligible IDs by distance then row ID, excluding self if supplied."""
        if metric is None:
            metric = GRAPH_METRICS[self.hnsw.space]
        if not isinstance(metric, DistanceMetric):
            raise ValueError("Unknown distance metric")
        ids = range(self.count) if eligible is None else eligible
        candidates = (i for i in ids if i != exclude
                      and i not in self.deleted and i not in self.uncommitted)
        return top_k(self.store, query, k, candidates, metric=metric, block_size=block_size,
                     weights=weights)

    @reading
    def filtered_search(  # pylint: disable=too-many-arguments
        self, query, k, eligible, metric=None, *, weights=None
    ):
        """Try matching graph space, with an exact fallback for small or sparse sets."""
        check_k(k)
        space = GRAPH_METRICS[self.hnsw.space]
        if weights is not None or metric not in (None, space):
            return self.exact(query, k, eligible, metric=metric, weights=weights)
        allowed = set(eligible).difference(self.deleted, self.uncommitted)
        if len(allowed) >= max(128, 2*k):
            row = validate_vector(query, self.dim, space == DistanceMetric.COSINE)
            try:
                labels, _ = self.hnsw.index.knn_query(
                    row, k=2*k, filter=allowed.__contains__, num_threads=1)
                pool = allowed.intersection(map(int, labels[0]))
                if len(pool) >= k:
                    allowed = pool
            except RuntimeError:
                # Native search can fail to fill k under a restrictive predicate.
                pass
        return self.exact(query, k, allowed, metric=metric)

    def _snapshot(self, factory, metric, *settings, retrain=False):
        # Readers may need to publish one new immutable snapshot. Search itself
        # runs outside this lock and retains its own reference during eviction.
        with self._index_lock:
            return self._refresh(factory, metric, *settings, retrain=retrain)

    def _refresh(self, factory, metric, *settings, retrain):
        """Refresh only added and removed rows of a compatible trained index."""
        key = (factory, metric)
        previous = self._secondary.lookup(key, settings)
        reuse = previous is not None
        if reuse and not retrain and previous.current(self):
            return previous.index
        hidden = self.deleted | self.uncommitted
        if len(hidden) == self.count:
            self._secondary.entries.pop(key, None)
            return None
        if retrain:
            index = factory(self.store, sorted(self._live_ids()), metric, *settings)
        elif reuse:
            index = previous.update(self, metric, hidden)
        else:
            index = load_or_build(self, factory, metric, settings, sorted(self._live_ids()))
        entry = Entry(index, settings, self.wal.sequence, self.count, hidden,
                      self.uncommitted.copy(), retrain or reuse)
        self._secondary.admit(self, key, entry)
        return index

    @serialized
    def retrain_indexes(self):
        """Relearn resident IVF and PQ models after a shift in the data distribution."""
        for (factory, metric), entry in list(self._secondary.entries.items()):
            self._snapshot(factory, metric, *entry.settings, retrain=True)
        flush(self, self._secondary.entries)

    @reading
    def ivf_search(  # pylint: disable=too-many-arguments
        self, query, k=5, eligible=None, *, nlist=16, nprobe=2, metric=None, profile=None
    ):
        """Probe centroid lists, then score eligible original rows exactly."""
        positive(nlist, 256, "nlist")
        if not isinstance(nprobe, str) or nprobe != "auto":
            positive(nprobe, nlist, "nprobe")
        check_k(k)
        if metric is None:
            metric = GRAPH_METRICS[self.hnsw.space]
        point = query_point(query, self.dim, metric)
        index = self._snapshot(InvertedFile, metric, nlist)
        if index is None:
            if profile is not None:
                profile.update(lists=0, probed=0, candidates=0)
            return []
        ids = index.candidates(point, k, nprobe, eligible, profile)
        # The current snapshot partitions live rows. No ID occurs in two lists.
        return rank_postings(self.store, query, k, ids, metric)

    @reading
    def pq_snapshot(self, *, parts=None, levels=16, metric=None, refine=False):
        """Return a frozen code index of current live rows, or None for an empty store."""
        if parts is None:
            parts = min(self.dim, 8)
        positive(parts, min(self.dim, 256), "parts")
        positive(levels, 256, "levels")
        if metric is None:
            metric = GRAPH_METRICS[self.hnsw.space]
        if metric not in (DistanceMetric.EUCLIDEAN, DistanceMetric.COSINE):
            raise ValueError("PQ requires Euclidean or cosine distance")
        if not isinstance(refine, bool):
            raise ValueError("refine must be a boolean")
        # Preserve the original on-disk signature for existing snapshots.
        settings = (parts, levels, True) if refine else (parts, levels)
        return self._snapshot(ProductIndex, metric, *settings)

    @reading
    def pq_search(  # pylint: disable=too-many-arguments
        self, query, k=5, eligible=None, *, metric=None, parts=None, levels=16, rerank=4,
        refine=False,
    ):
        """Use codes for candidate selection and return exact distances for the shortlist."""
        positive(rerank, 64, "rerank")
        check_k(k)
        if metric is None:
            metric = GRAPH_METRICS[self.hnsw.space]
        query_point(query, self.dim, metric)
        index = self.pq_snapshot(parts=parts, levels=levels, metric=metric, refine=refine)
        if index is None:
            return []
        hits = index.search(query, k * rerank, eligible)
        return self.exact(query, k, (hit["id"] for hit in hits), metric=metric)

    def _maybe_checkpoint(self):
        if self.wal.sequence - self.wal.base >= self.checkpoint_every:
            self.checkpoint()

    @serialized
    def checkpoint(self):
        """Publish the complete graph before rotating recovery files."""
        self._save_index()
        try:
            self.wal.checkpoint(self.deleted)
            flush(self, self._secondary.entries)
        except Exception:
            self.close()
            raise

    def _save_index(self):
        """Save the HNSW index to disk."""
        if self.hnsw.retired:
            self._rebuild()
        temp = self.db_path / "hnsw.index.tmp"
        self.hnsw.save(temp)
        if temp.stat().st_size != self.hnsw.index.index_file_size():
            raise OSError("Incomplete graph snapshot")
        with temp.open("rb") as stream:
            os.fsync(stream.fileno())
        manifest = self._manifest(temp)
        publish(temp, self.db_path / "hnsw.index")
        write_json(self.db_path / "hnsw.json", manifest)

    def close(self):
        """Close the storage resources."""
        if hasattr(self, "store"):
            with self.lock:
                try:
                    if not self.closed and self.owner == os.getpid():
                        flush(self, self._secondary.entries)
                finally:
                    self.closed = True
                    self.hnsw = None
                    self._secondary.entries.clear()
                    self.store.close()

    @property
    def count(self) -> int:
        """Return the current number of vectors in the database."""
        return len(self.store)

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def __len__(self):
        """Return the current number of vectors in the database."""
        return self.count

    def __del__(self):
        """Ensure the resources are closed on deletion."""
        self.close()
