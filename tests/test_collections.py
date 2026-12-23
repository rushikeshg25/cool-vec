"""Persisted configuration and owner isolation."""
import pytest

from vec_db import Catalog


def test_collections(tmp_path):
    """Same names for different principals must never share results."""
    catalog = Catalog(tmp_path, owner="alice")
    with catalog.create("docs", dim=2, capacity=5, index_settings={"ef": 27},
                        identity={"model": "fixture", "dimension": 2}) as docs:
        docs.add([1, 0])
        docs.checkpoint()
    with catalog.create("points", dim=3, space="l2") as points:
        points.add([0, 0, 0])
    other = Catalog(tmp_path, owner="bob")
    assert not other.names()
    with pytest.raises(FileNotFoundError):
        other.open("docs")
    with other.create("docs", dim=2) as empty:
        assert not empty.search([1, 0])
    reopened = Catalog(tmp_path, owner="alice")
    assert reopened.names() == ["docs", "points"]
    with reopened.open("docs") as docs:
        assert docs.search([1, 0])[0]["distance"] == 0
        assert docs.hnsw.index.ef == 27
        assert docs.store.capacity == 5
    with reopened.open("points") as points:
        assert points.search([3, 4, 0])[0]["distance"] == 5
    with pytest.raises(ValueError):
        other.open("../alice")
