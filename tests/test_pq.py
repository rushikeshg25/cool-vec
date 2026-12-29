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


def test_refined_codebooks(tmp_path, monkeypatch):
    """A deterministic restart keeps the lower reconstruction error at fixed width."""
    rng = np.random.default_rng(12)
    rows = rng.standard_normal((512, 8), dtype="f")
    query = rng.standard_normal(8, dtype="f")
    options = {"levels": 64, "parts": 2}

    def distortion(index):
        data = index.arrays()
        reconstructed = np.hstack([data[f"book{i}"][code]
                                   for i, code in enumerate(data["codes"].T)])
        return np.sum((rows - reconstructed)**2)

    with VecDB(tmp_path, 8, 513, "l2") as db:
        for group in np.split(rows, 4):
            db.add_batch(group)
        base = db.pq_snapshot(**options)
        refined = db.pq_snapshot(**options, refine=True)
        assert base.stats()["code_bytes"] == refined.stats()["code_bytes"] == 1024
        assert distortion(refined) <= distortion(base)
        db.add(query)
        expected = db.pq_search(query, **options, refine=True, eligible=[512])
        assert expected == [{"id": 512, "distance": 0.0}]
        with pytest.raises(ValueError):
            db.pq_snapshot(refine="yes")
    with VecDB(tmp_path, 8) as db:
        monkeypatch.setattr("vec_db.storage.pq.train", lambda *_: pytest.fail("unexpected fit"))
        assert db.pq_search(query, **options, refine=True, eligible=[512]) == expected


def test_byte_codes(tmp_path):
    """All 256 code values survive the wide codebook path."""
    rows = np.arange(256, dtype="f").reshape(-1, 1)
    with VecDB(tmp_path, 1, 256, "l2") as db:
        for group in np.split(rows, 2):
            db.add_batch(group)
        snapshot = db.pq_snapshot(levels=256, refine=True)
        encoded = snapshot.arrays()
        assert encoded["codes"].max() == 255
        np.testing.assert_array_equal(encoded["book0"][encoded["codes"][:, 0]], rows)


@pytest.mark.parametrize("space", ["cosine", "l2"])
def test_partial_selection(tmp_path, space, monkeypatch):
    """Scan several tied blocks, sort winners once and preserve every reference label."""
    rng = np.random.default_rng(28)
    rows = rng.standard_normal((4352, 6), dtype="f")
    query = rows[111]
    with VecDB(tmp_path, 6, len(rows), space, checkpoint_every=5000) as db:
        db.hnsw.index.set_num_threads(1)
        for group in np.split(rows, 34):
            db.add_batch(group)
        db.quarantine({0, 2, 4})
        db.pq_snapshot(parts=2, levels=2)
        db.quarantine(set())
        # Newly visible low labels are appended after the original chunks.
        snapshot = db.pq_snapshot(parts=2, levels=2)
        full = snapshot.search(query, len(rows))
        eligible = set(range(0, len(rows), 2))
        expected = [r for r in full if r["id"] in eligible][:15]
        calls = []
        order = np.lexsort

        def track(keys):
            calls.append(len(keys[0]))
            return order(keys)

        monkeypatch.setattr(np, "lexsort", track)
        assert snapshot.search(query, 15, eligible) == expected
        assert snapshot.search(query, 15) == full[:15]
        assert calls and max(calls) <= 15
