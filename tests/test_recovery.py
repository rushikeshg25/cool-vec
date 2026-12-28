"""The graph is replaceable derived state."""
import pytest

from vec_db import Catalog, VecDB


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


def test_retire(tmp_path, monkeypatch):
    """Bound tombstones, recover native errors and publish only live labels."""
    with VecDB(tmp_path, 2, 32) as db:
        db.add_batch([[i, 1] for i in range(20)])
        graph = db.hnsw
        db.delete(0)
        db.replace(1, [5, 2])
        assert db.hnsw is graph and graph.retired == 2
        assert {m["id"] for m in db.search([0, 1], 100)} == set(range(2, 21))

        def fail(_idx):
            raise RuntimeError("native error")

        monkeypatch.setattr(graph, "retire", fail)
        db.delete(2)
        assert db.hnsw is not graph
        db.delete(3)
        db.checkpoint()
        assert not db.hnsw.retired
        db.delete(4)
    with VecDB(tmp_path, 2, 32) as db:
        assert set(db.hnsw.index.get_ids_list()) == set(range(5, 21))


def test_reuse_quarantined_graph(tmp_path, monkeypatch):
    """An orphan should trigger only one build, even on a corrupt cache."""
    catalog = Catalog(tmp_path, owner="a")
    with catalog.create("notes", dim=2) as records:
        records.add([1, 0])
        records.engine.add([0, 1])
        path = records.engine.db_path
    events = []

    def trace(method):
        def wrapped(db):
            events.append(method.__name__)
            return method(db)
        return wrapped

    for name in ("_load_index", "_rebuild", "_save_index"):
        monkeypatch.setattr(VecDB, name, trace(getattr(VecDB, name)))
    for rebuild in (True, False, True):
        events.clear()
        with catalog.open("notes") as records:
            assert records.engine.uncommitted == {1}
            assert len(records.search([0, 1])) == 1
        assert events == ["_load_index"] + (["_rebuild", "_save_index"] if rebuild else [])
        if not rebuild:
            (path / "hnsw.index").write_bytes(b"invalid")


def test_filtered_native(tmp_path):
    """Skip 128 closer labels while traversing the graph and exclude orphans."""
    with VecDB(tmp_path, 2, 260) as db:
        db.add_batch([[1, 0]]*128)
        db.add_batch([[0, 1]]*128)
        db.add_batch([[1, 0], [1, 0]])
        db.delete(256)
        db.quarantine({257})
        hits = db.filtered_search([1, 0], 10, range(128, 258))
        assert len(hits) == 10 and all(128 <= h["id"] < 256 for h in hits)
