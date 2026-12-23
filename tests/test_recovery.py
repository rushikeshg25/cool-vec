"""The graph is replaceable derived state."""
import pytest

from vec_db import VecDB


@pytest.mark.parametrize("damage", ["missing", "truncated", "swapped", "stale"])
def test_rebuild(engine, tmp_path, damage):
    """Only load a snapshot matching the current live rows and settings."""
    engine.add([1, 0])
    engine.add([0, 1])
    engine.delete(0)
    engine.checkpoint()
    engine.close()
    index = tmp_path / "hnsw.index"
    manifest = tmp_path / "hnsw.json"
    if damage == "missing":
        index.unlink()
    elif damage == "truncated":
        index.write_bytes(b"bad snapshot")
    elif damage == "stale":
        manifest.write_text("{}", encoding="utf8")
    else:
        other = VecDB(tmp_path / "other", 2, 16)
        other.add([0, 1])
        other.add([1, 0])
        other.delete(0)
        other.checkpoint()
        other.close()
        for path in [index, manifest]:
            path.write_bytes((tmp_path / "other" / path.name).read_bytes())
    reopened = VecDB(tmp_path, 2, 16)
    assert reopened.hnsw.index.get_ids_list() == [1]
    assert reopened.search([0, 1]) == [{"id": 1, "distance": 0.0}]
    assert index.exists() and manifest.exists()
    reopened.close()
