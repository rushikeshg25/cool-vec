"""Disposable IVF and PQ snapshots. Only the vector store and WAL own data."""
from dataclasses import dataclass
import json
import os
from zipfile import BadZipFile

import numpy as np

from .files import publish
from .ivf import InvertedFile
from .pq import ProductIndex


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
