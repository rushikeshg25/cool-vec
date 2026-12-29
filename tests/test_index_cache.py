"""The retained index budget is independent of correctness and snapshot lifetime."""
from unittest.mock import patch

import pytest

from api.service_store import storage_settings
from vec_db import Catalog, DistanceMetric, VecDB


@pytest.mark.parametrize("value", [-1, True, 0.5, "800", None])
def test_invalid_budget(tmp_path, value):
    """Validate before creating files."""
    with pytest.raises(ValueError, match="index_cache_bytes"):
        VecDB(tmp_path, 2, 4, index_cache_bytes=value)
    assert not list(tmp_path.iterdir())


def test_zero_budget(tmp_path, monkeypatch):
    """Disable retention in the service or catalog while keeping disk reuse."""
    monkeypatch.setenv("VEC_DB_INDEX_CACHE_BYTES", "0")
    assert storage_settings()["index_cache_bytes"] == 0
    monkeypatch.setenv("VEC_DB_INDEX_CACHE_BYTES", "-1")
    with pytest.raises(ValueError):
        storage_settings()
    with Catalog(tmp_path, owner="a").create("docs", dim=2, index_cache_bytes=0) as docs:
        docs.add([1, 0])
        expected = docs.pq_search([1, 0])
        with patch("vec_db.storage.pq.train", side_effect=AssertionError("unexpected refit")):
            assert docs.pq_search([1, 0]) == expected
        stats = docs.engine.stats()["index_cache"]
        assert stats["entries"] == stats["bytes"] == stats["hits"] == 0
        assert stats["misses"] == 2


def test_lru(tmp_path):
    """Touching PQ protects it, then growing past the limit drops the new index."""
    query = [1, 0]
    with VecDB(tmp_path, 2, 128) as db:
        db.add_batch([query, [0, 1]])
        db.pq_snapshot()
        db.ivf_search(query)
        budget = db.stats()["index_cache"]["bytes"]
    with VecDB(tmp_path, 2, index_cache_bytes=budget) as db:
        frozen = db.pq_snapshot()
        db.ivf_search(query)
        assert db.stats()["index_cache"]["bytes"] == budget
        assert db.pq_snapshot() is frozen
        db.ivf_search(query, metric=DistanceMetric.EUCLIDEAN)
        assert db.pq_snapshot() is frozen
        info = db.stats()["index_cache"]
        assert (info["hits"], info["misses"], info["evictions"]) == (2, 3, 1)
        db.add_batch([[1, i] for i in range(100)])
        assert db.pq_snapshot().stats()["rows"] == 102
        info = db.stats()["index_cache"]
        assert info["bytes"] <= budget and info["entries"] == 1
        assert info["evictions"] == 1
    assert frozen.stats()["rows"] == 2
    assert frozen.search(query, 1)[0]["id"] == 0
    with VecDB(tmp_path, 2) as db, patch("vec_db.storage.pq.train",
                                       side_effect=AssertionError("refit after overflow")):
        assert db.pq_snapshot().stats()["rows"] == 102


def test_snapshot_arrays_are_detached(tmp_path):
    """Modifying an export cannot change ranking inside the shared cache."""
    with VecDB(tmp_path, 2, 8, "l2") as db:
        db.add_batch([[i, 1] for i in range(5)])
        query = [4, 1]
        expected = db.exact(query, 1)
        assert db.pq_search(query, 1, rerank=1) == expected
        exported = db.pq_snapshot().arrays()
        for array in exported.values():
            array.fill(0)
        assert db.pq_search(query, 1, rerank=1) == expected
