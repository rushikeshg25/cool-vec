"""Growth and recovery at segment boundaries."""
import errno

import numpy as np
import pytest

from vec_db import Catalog, VecDB
from vec_db.storage.files import write_json


def test_growth(tmp_path):
    """Adopt an existing v2 store without rewriting its first label."""
    with VecDB(tmp_path, 2, 2) as db:
        db.add([1, 0])
    rows = [[1, i] for i in range(1, 8)]
    with VecDB(tmp_path, 2, 2, grow=True) as db:
        assert db.add_batch(rows) == list(range(1, 8))
        assert db.hnsw.capacity == 8
        db.checkpoint()
    with VecDB(tmp_path, 2) as db:
        assert db.add([1, 8]) == 8
        np.testing.assert_equal(db.get_batch([7, 0, 7, 2]), [[1, 7], [1, 0], [1, 7], [1, 2]])
        assert db.search([1, 8], 1)[0]["id"] == 8


@pytest.mark.parametrize("stage", ["allocate", "publish"])
def test_rollover_failure(tmp_path, monkeypatch, stage):
    """The previous layout and IDs survive failed provisioning."""
    def stop(*_args):
        raise OSError(errno.ENOSPC, "injected")

    with VecDB(tmp_path, 2, 1, grow=True) as db:
        db.add([1, 0])
        with monkeypatch.context() as patch:
            target = ("os.posix_fallocate" if stage == "allocate"
                      else "vec_db.storage.segments.write_json")
            patch.setattr(target, stop)
            with pytest.raises(OSError):
                db.add([0, 1])
    with VecDB(tmp_path, 2) as db:
        assert list(db.get(0)) == [1, 0]
        assert db.add([0, 1]) == 1


@pytest.mark.parametrize("published", [False, True])
def test_collection_rollover_error(tmp_path, monkeypatch, published):
    """Keep a referenced file after rename, discard a failed staging file."""
    catalog = Catalog(tmp_path, owner="sample")

    def fail(path, value):
        if published:
            write_json(path, value)
        raise OSError(errno.ENOSPC, "injected")

    with catalog.create("items", dim=2, capacity=1, grow=True) as items:
        items.add([1, 0], record_id="first")
        with monkeypatch.context() as patch:
            patch.setattr("vec_db.storage.segments.write_json", fail)
            with pytest.raises(OSError) as error:
                items.add([0, 1], record_id="second")
        assert error.value.errno == errno.ENOSPC
        assert items.closed
    assert len(list(tmp_path.rglob("part-*.bin"))) == int(published)
    with catalog.open("items") as items:
        assert list(items.get("first")) == [1, 0]
        assert items.add([0, 1], record_id="second") == "second"


def test_count_after_reserve(tmp_path):
    """Empty trailing parts must not contribute to row count."""
    for size in [1, 2, 3, 4]:
        with VecDB(tmp_path, 2, 2, grow=True) as db:
            db.store.reserve(12)
            assert len(db) == sum(map(len, db.store.parts))
            db.add_batch([[1, 2]] * size)
            assert len(db) == sum(map(len, db.store.parts))
            with pytest.raises(IndexError):
                db.get(len(db))


def test_stats(tmp_path):
    """Counters update on mutation and belong only to the current generation."""
    catalog = Catalog(tmp_path, owner="a")
    with catalog.create("notes", dim=2, capacity=1, grow=True) as docs:
        assert docs.engine.stats()["checkpoint_age_seconds"] is None
        docs.add([1, 0])
        docs.add([0, 1])
        docs.delete(0)
        info = docs.engine.stats()
        assert info["segments"] == 2 and info["deleted"] == info["live"] == 1
        assert info["pending_wal_bytes"] > 0 and info["pending_mutations"] == 3
        assert info["last_rebuild_ms"] >= 0 and info["allocated_bytes"] > 0
        docs.checkpoint()
    with catalog.open("notes") as docs:
        info = docs.engine.stats()
        assert info["checkpoint_age_seconds"] >= 0 and info["index_bytes"] > 0
        assert not info["pending_wal_bytes"]
    catalog.compact("notes")
    with catalog.open("notes") as docs:
        assert docs.engine.stats()["deleted"] == 0
