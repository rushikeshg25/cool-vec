"""Snapshot frequency and interrupted publication."""
import pytest

from vec_db import VecDB


def test_frequency(tmp_path):
    """Uncheckpointed writes must remain recoverable."""
    db = VecDB(tmp_path, 2, 20, checkpoint_every=4)
    for i in range(3):
        db.add([1, i])
    assert not (tmp_path / "hnsw.index").exists()
    db.add([1, 3])
    assert db.wal.base == 4
    db.delete(1)
    db.checkpoint()
    db.close()
    other = VecDB(tmp_path, 2, 20)
    assert {r["id"] for r in other.search([1, 1])} == {0, 2, 3}
    other.close()


def test_interrupted(engine, tmp_path, monkeypatch):
    """Losing publication after graph replacement keeps the old log."""
    engine.add([1, 0])
    engine.checkpoint()
    engine.add([0, 1])
    path = engine.wal.path

    def fail(*_args):
        raise OSError("publication failed")

    with monkeypatch.context() as patch:
        patch.setattr("vec_db.storage.vec_db.write_json", fail)
        with pytest.raises(OSError):
            engine.checkpoint()
        assert path.stat().st_size > 0
    engine.close()
    reopened = VecDB(tmp_path, 2, 16)
    assert reopened.search([0, 1], 1)[0]["id"] == 1
    reopened.close()


def test_missing_position(engine, tmp_path):
    """Never treat a checkpointed directory as new if its pointer is lost."""
    engine.add([1, 0])
    engine.delete(0)
    engine.checkpoint()
    engine.close()
    (tmp_path / "wal.json").unlink()
    with pytest.raises(ValueError, match="Missing log"):
        VecDB(tmp_path, 2, 16)
