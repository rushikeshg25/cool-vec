"""A caught interruption must be as safe as a process restart."""
import pytest

from vec_db import Catalog, VecDB


@pytest.mark.parametrize("action", ["add", "batch", "replace", "delete", "checkpoint"])
def test_interrupted_commit(engine, tmp_path, monkeypatch, action):
    """Interrupt immediately after publishing a log position."""
    engine.add([1, 0])
    publish = engine.wal._publish  # pylint: disable=protected-access

    def stop(*args):
        publish(*args)
        raise KeyboardInterrupt

    monkeypatch.setattr(engine.wal, "_publish", stop)
    operations = {"add": lambda: engine.add([0, 1]),
                  "batch": lambda: engine.add_batch([[0, 1], [1, 1]]),
                  "replace": lambda: engine.replace(0, [0, 1]),
                  "delete": lambda: engine.delete(0), "checkpoint": engine.checkpoint}
    with pytest.raises(KeyboardInterrupt):
        operations[action]()
    assert engine.closed
    with pytest.raises(RuntimeError, match="closed"):
        engine.add([1, 2])
    expected = {"add": [0, 1], "batch": [0, 1, 2], "replace": [1],
                "delete": [], "checkpoint": [0]}[action]
    for _ in range(2):
        with VecDB(tmp_path, 2) as db:
            assert sorted(r["id"] for r in db.search([1, 0])) == expected


def test_interrupted_registry(tmp_path, monkeypatch):
    """A committed vector without a registry entry stays hidden."""
    catalog = Catalog(tmp_path, owner="fixture")
    with catalog.create("items", dim=2, capacity=4) as items:
        def stop(*_args):
            raise KeyboardInterrupt

        monkeypatch.setattr(items, "_assign", stop)
        with pytest.raises(KeyboardInterrupt):
            items.add([1, 0])
        assert items.closed
    with catalog.open("items") as items:
        assert not items.search([1, 0])
