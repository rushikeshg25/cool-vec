"""Cross-layer checks for visibility, recovery and record ownership."""
import numpy as np
import pytest

from vec_db import Catalog, VecDB


def test_row_selectors(engine):
    """Reject masks and treat tuples as row IDs, never as matrix coordinates."""
    engine.add_batch([[1, 0], [0, 1], [1, 1]])
    engine.delete(2)
    for value in (True, np.bool_(True)):
        with pytest.raises(IndexError):
            engine.get(value)
        with pytest.raises(IndexError):
            engine.get_batch([value])
    assert engine.get_batch((1, 0)).tolist() == [[0, 1], [1, 0]]
    with pytest.raises(IndexError):
        engine.get_batch(iter([2]))


def test_failed_graph_refresh(engine, tmp_path, monkeypatch):
    """A failed delete rebuild must leave no searchable stale labels."""
    engine.add_batch([[1, 0], [0, 1]])

    def unavailable(_space):
        raise RuntimeError("graph unavailable")

    monkeypatch.setattr(engine, "_graph", unavailable)
    with pytest.raises(RuntimeError, match="graph unavailable"):
        engine.delete(0)
    with pytest.raises(RuntimeError, match="closed"):
        engine.search([1, 0])
    with VecDB(tmp_path, 2) as reopened:
        assert [r["id"] for r in reopened.search([1, 0])] == [1]


def test_missing_registry_table(tmp_path):
    """Compaction must refuse an incomplete registry before retiring any data."""
    catalog = Catalog(tmp_path, owner="sample")
    with catalog.create("items", dim=2, capacity=4) as items:
        items.add([1, 0], record_id="first")
        items.sql.execute("DROP TABLE records")
    with pytest.raises(ValueError, match="registry"):
        catalog.compact("items")
    assert (catalog.directory / "items/data/vectors.bin").exists()


def test_unbound_replay(engine, tmp_path, monkeypatch):
    """Pending inserts have unknown provenance even before row materialization."""
    def stop(_row):
        raise OSError("interrupted")

    monkeypatch.setattr(engine.store, "add", stop)
    with pytest.raises(OSError):
        engine.add([1, 0])
    with pytest.raises(ValueError, match="identity"):
        with VecDB(tmp_path, 2, identity={"dimension": 2, "model": "new"}):
            pass
    assert not (tmp_path / "embedding.json").exists()
    with VecDB(tmp_path, 2) as reopened:
        assert reopened.get(0).tolist() == [1, 0]


def test_closed_collection_cannot_retire_another_key(tmp_path, monkeypatch):
    """Losing the engine lock must stop subsequent metadata mutations."""
    def unavailable(_space):
        raise RuntimeError("graph unavailable")

    catalog = Catalog(tmp_path, owner="sample")
    with catalog.create("items", dim=2, capacity=4) as items:
        items.add([1, 0], record_id="first")
        items.add([0, 1], record_id="second")
        monkeypatch.setattr(items.engine, "_graph", unavailable)
        with pytest.raises(RuntimeError, match="graph unavailable"):
            items.delete("first")
        with pytest.raises(RuntimeError, match="closed"):
            items.delete("second")
    with catalog.open("items") as reopened:
        assert reopened.get("second").tolist() == [0, 1]


def test_batch_validates_stored_precision(engine):
    """A finite float64 input can still overflow when stored as float32."""
    with np.errstate(over="ignore"), pytest.raises(ValueError):
        engine.store.add_batch(np.array([[1e100, 0.0]]))
    assert engine.count == 0
