"""Test compressed retrieval separately from rescoring the original vectors."""
import numpy as np
import pytest

from vec_db import Catalog, DistanceMetric, VecDB


@pytest.mark.parametrize("space", ["l2", "cosine"])
def test_codes(tmp_path, space):
    """With enough centers, a detached index recovers all scores within float32 error."""
    rows = np.random.default_rng(4).normal(size=(33, 7))
    q = rows[5]
    with VecDB(tmp_path, 7, 8, space, grow=True) as db:
        assert db.pq_snapshot() is None
        assert db.pq_search(q) == []
        db.add_batch(rows)
        reference = db.exact(q, len(rows))
        frozen = db.pq_snapshot(parts=3, levels=64)
        assert frozen.stats()["code_bytes"] == 33*3
        assert db.pq_search(q, 8, parts=3, levels=2, rerank=5) == reference[:8]
        assert db.pq_search(q, 4, [1, 1, 2], parts=3) == db.exact(q, 4, [1, 2])
        db.quarantine({5})
        assert db.pq_search(q, 1)[0]["id"] != 5
        db.quarantine(set())
        db.delete(5)
        assert db.pq_search(q, 1)[0]["id"] != 5
        idx = db.add(q)
        assert db.pq_search(q, 1, parts=3, levels=64)[0]["id"] == idx
    detached = frozen.search(q, len(rows))
    assert [hit["id"] for hit in detached] == [hit["id"] for hit in reference]
    np.testing.assert_allclose([hit["distance"] for hit in detached],
                               [hit["distance"] for hit in reference], atol=1e-6)


def test_collapsed_codes(tmp_path):
    """Handle ties, one codeword, zero reconstruction, and invalid configurations."""
    with Catalog(tmp_path, owner="a").create("v", dim=2) as docs:
        docs.add([1, 0], record_id="right")
        docs.add([-1, 0], record_id="left")
        assert docs.pq_search([-1, 0], 1, levels=1)[0]["id"] == "left"
        snapshot = docs.engine.pq_snapshot(levels=1)
        assert snapshot.search([1, 0], 1) == [{"id": 0, "distance": 1.0}]
        for options in ({"parts": 3}, {"parts": 0}, {"levels": 257}, {"rerank": False},
                        {"metric": DistanceMetric.DOT_PRODUCT}):
            with pytest.raises(ValueError):
                docs.pq_search([1, 0], **options)
