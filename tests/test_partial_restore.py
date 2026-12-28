"""Partial recovery sets must not be treated as fresh vector stores."""
import pytest

from vec_db import VecDB


@pytest.mark.parametrize("checkpoint", [True, False])
@pytest.mark.parametrize("operation", ["delete", "replace"])
def test_lost_recovery_files(tmp_path, checkpoint, operation):
    """Keep evidence intact even when all log files are absent."""
    with VecDB(tmp_path, 2, 4) as db:
        db.add([1, 0])
        if operation == "delete":
            db.delete(0)
        else:
            db.replace(0, [0, 1])
        if checkpoint:
            db.checkpoint()
    with VecDB(tmp_path, 2) as db:
        with pytest.raises(IndexError):
            db.get(0)
        for search in (db.search, db.exact):
            assert 0 not in [row["id"] for row in search([1, 0])]
    for name in ("wal.json", "redo-0.log", "deleted-2.json"):
        (tmp_path / name).unlink(missing_ok=True)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with pytest.raises(ValueError, match="Missing log"):
        VecDB(tmp_path, 2, grow=True)
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}


def test_missing_primary(engine, tmp_path):
    """Do not silently replace a lost empty primary file either."""
    engine.close()
    path = tmp_path / "vectors.bin"
    path.unlink()
    with pytest.raises(ValueError, match="Missing primary"):
        VecDB(tmp_path, 2, 4)
    assert not path.exists()
