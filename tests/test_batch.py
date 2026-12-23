"""Atomic validation, replay and key ordering."""
import pytest

from vec_db import Catalog, VecDB


def test_batch_failure(engine, tmp_path, monkeypatch):
    """Invalid batches write nothing. A fully logged group replays in order."""
    rows = [[1, 0], [0, 1]]
    with pytest.raises(ValueError):
        engine.add_batch(rows + [[1]])
    with pytest.raises(RuntimeError):
        engine.add_batch(rows * 9)
    assert engine.wal.sequence == engine.count == 0

    def stop(_rows):
        raise OSError("interrupted")

    monkeypatch.setattr(engine.store, "add_batch", stop)
    with pytest.raises(OSError):
        engine.add_batch(rows)
    with VecDB(tmp_path, 2, 16) as db:
        assert db.get_batch([0, 1]).tolist() == rows
        assert db.add_batch(rows) == [2, 3]


def test_batch_keys(tmp_path):
    """Reject duplicate IDs before allocating slots."""
    with Catalog(tmp_path, owner="test").create("notes", dim=2) as notes:
        item = {"vector": [1, 0], "record_id": "one"}
        with pytest.raises(ValueError, match="Duplicate"):
            notes.add_batch([item, item])
        assert notes.engine.count == 0
        assert notes.add_batch([item, {"vector": [0, 1]}]) == ["one", 0]
