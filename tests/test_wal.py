"""Committed log frames are replayed at most once in effect."""
import errno

import pytest

from vec_db import VecDB


def test_replay(engine, tmp_path, monkeypatch):
    """Simulate interruption after sync but before the binary row write."""
    def no_space(_vec):
        raise OSError(errno.ENOSPC, "disk full")

    monkeypatch.setattr(engine.store, "add", no_space)
    with pytest.raises(OSError):
        engine.add([1, 0])
    engine.close()
    for _ in range(2):
        db = VecDB(tmp_path, 2, 16)
        assert db.count == 1
        assert list(db.get(0)) == [1, 0]
        db.close()


def test_mutations(engine, tmp_path):
    """Replacement and deletion replay without reviving stale labels."""
    engine.add([1, 0])
    new_id = engine.replace(0, [0, 1])
    engine.add([1, 1])
    engine.delete(2)
    engine.close()
    for _ in range(2):
        db = VecDB(tmp_path, 2, 16)
        assert [r["id"] for r in db.exact([0, 1])] == [new_id]
        db.close()


def test_wal_damage(engine, tmp_path):
    """Ignore an unpublished tail but never skip a damaged committed record."""
    engine.add([1, 0])
    engine.add([0, 1])
    path = engine.wal.path
    engine.close()
    with path.open("ab") as output:
        output.write(b"incomplete")
    reopened = VecDB(tmp_path, 2, 16)
    assert reopened.count == 2
    reopened.close()
    raw = bytearray(path.read_bytes())
    raw[8] ^= 1
    path.write_bytes(raw)
    with pytest.raises(ValueError, match="log"):
        VecDB(tmp_path, 2, 16)
