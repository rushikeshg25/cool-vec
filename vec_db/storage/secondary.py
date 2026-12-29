"""Disposable IVF and PQ snapshots. Only the vector store and WAL own data."""
from collections import OrderedDict
from dataclasses import dataclass
import json
import os
from sys import getsizeof
from zipfile import BadZipFile

import numpy as np

from .files import publish
from .ivf import InvertedFile
from .pq import ProductIndex


DEFAULT_CACHE_BYTES = 64 * 1024**2


def _load(path, stamp, factory, ids, metric):
    if not path.is_file() or path.is_symlink():
        return None
    try:
        with np.load(path, allow_pickle=False) as arrays:
            if not np.array_equal(arrays["signature"], json.dumps(stamp)):
                return None
            return factory.restore(arrays, ids, metric, stamp)
    except (OSError, ValueError, TypeError, IndexError, KeyError, EOFError, BadZipFile):
        return None


def save(path, stamp, index):
    """Atomically replace one derived file. A cache write failure is nonfatal."""
    temp = path.with_suffix(".npz.tmp")
    try:
        temp.unlink(missing_ok=True)
        with temp.open("xb") as output:
            np.savez(output, signature=json.dumps(stamp), **index.arrays())
            output.flush()
            os.fsync(output.fileno())
        publish(temp, path)
    except OSError:
        # An incomplete temporary file is ignored and overwritten next time.
        pass


def location(db, factory, metric, settings):
    """Describe the current cache generation."""
    path = db.db_path / f"secondary-{factory.kind}-{metric.value}.npz"
    stamp = {"version": 1, "dataset": db.wal.binding["id"], "sequence": db.wal.sequence,
             "rows": db.store.fingerprint(), "dim": db.dim, "settings": settings,
             "kind": factory.kind, "metric": metric.value}
    return path, stamp


def load_or_build(db, factory, metric, settings, ids):
    """Reuse a snapshot only if its labels still match exactly the live rows."""
    if not ids:
        return None
    path, stamp = location(db, factory, metric, settings)
    index = _load(path, stamp, factory, ids, metric)
    if index is None:
        index = factory(db.store, ids, metric, *settings)
        save(path, stamp, index)
    return index


@dataclass
class Entry:
    """The visibility boundary of a cached, immutable index."""

    index: InvertedFile | ProductIndex
    settings: tuple
    sequence: int
    count: int
    hidden: set
    quarantine: set
    dirty: bool = False

    @property
    def nbytes(self):
        """Array payloads plus both visibility sets and an allowance per slot ID."""
        sets = (self.hidden, self.quarantine)
        return self.index.nbytes + sum(getsizeof(s) + len(s)*getsizeof(0) for s in sets)

    def current(self, db):
        """Quarantine changes independently of journal commits."""
        return db.wal.sequence == self.sequence and db.uncommitted == self.quarantine

    def update(self, db, metric, hidden):
        """Compute a delta using append-only IDs without scanning earlier vectors."""
        added = sorted((self.hidden - hidden) | (set(range(self.count, db.count)) - hidden))
        removed = list(hidden - self.hidden)
        return self.index.updated(db.store, added, removed, metric)


def flush(db, entries):
    """Flush updated caches only if they match the store at publication."""
    for (factory, metric), entry in entries.items():
        if entry.dirty and entry.current(db):
            save(*location(db, factory, metric, entry.settings), entry.index)
            entry.dirty = False


class IndexCache:
    """Per-handle LRU. Callers hold the snapshot mutex or exclusive database lock."""

    def __init__(self, budget):
        if isinstance(budget, bool) or not isinstance(budget, int) or budget < 0:
            raise ValueError("index_cache_bytes must be a nonnegative integer")
        self.budget = budget
        self.entries = OrderedDict()
        self.hits = self.misses = self.evictions = 0

    def lookup(self, key, settings):
        """A compatible snapshot can serve the request directly or accept a delta."""
        entry = self.entries.get(key)
        if entry is None or entry.settings != settings:
            self.misses += 1
            return None
        self.entries.move_to_end(key)
        self.hits += 1
        return entry

    def _size(self):
        return sum(entry.nbytes for entry in self.entries.values())

    def admit(self, db, key, entry):
        """Oversized searches can finish without displacing unrelated entries."""
        self.entries.pop(key, None)
        size = entry.nbytes
        if size > self.budget:
            flush(db, {key: entry})
            return
        while self._size() + size > self.budget:
            old_key, old = self.entries.popitem(last=False)
            self.evictions += 1
            flush(db, {old_key: old})
        self.entries[key] = entry

    def stats(self):
        """Report retained payload and lifetime reuse counters."""
        return {"budget_bytes": self.budget, "bytes": self._size(), "entries": len(self.entries),
                "hits": self.hits, "misses": self.misses, "evictions": self.evictions}
