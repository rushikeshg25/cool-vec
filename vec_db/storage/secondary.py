"""Disposable IVF and PQ snapshots. Only the vector store and WAL own data."""
import json
import os
from zipfile import BadZipFile

import numpy as np

from .files import publish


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


def load_or_build(db, factory, metric, settings, ids):
    """Reuse a snapshot only if its labels still match exactly the live rows."""
    if not ids:
        return None
    path = db.db_path / f"secondary-{factory.kind}-{metric.value}.npz"
    stamp = {"version": 1, "dataset": db.wal.binding["id"], "sequence": db.wal.sequence,
             "rows": db.store.fingerprint(), "dim": db.dim, "settings": settings,
             "kind": factory.kind, "metric": metric.value}
    index = _load(path, stamp, factory, ids, metric)
    if index is None:
        index = factory(db.store, ids, metric, *settings)
        save(path, stamp, index)
    return index
