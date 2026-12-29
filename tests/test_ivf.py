"""Compare inverted lists with exact scans through mutations and filters."""
import numpy as np
import pytest

from vec_db import Catalog, DistanceMetric, VecDB


@pytest.mark.parametrize("space", ["l2", "cosine"])
def test_probe_every_list(tmp_path, space):
    """Full probing must agree with independent exact scoring including ties."""
    query = [1, 2, 3, 4]
    rows = np.random.default_rng(5).normal(size=(128, 4))
    with VecDB(tmp_path, 4, capacity=16, space=space, grow=True) as db:
        assert db.ivf_search(query) == []
        db.add_batch(rows)
        profile = {}
        db.ivf_search(query, nlist=8, nprobe=1, profile=profile)
        assert profile["candidates"] < len(rows)
        assert db.ivf_search(query, 20, nlist=8, nprobe=8) == db.exact(query, 20)
        assert db.ivf_search(query, 5, iter([42, 42, 50]), nprobe=1) == db.exact(query, 5, [42, 50])
        idx = db.add(query)
        assert db.ivf_search(query, 1)[0]["id"] == idx
        db.quarantine({idx})
        assert db.ivf_search(query, 1)[0]["id"] != idx
        db.quarantine(set())
        db.delete(idx)
        assert db.ivf_search(query, 128, nprobe=16) == db.exact(query, 128)
        db.checkpoint()
    with VecDB(tmp_path, 4, capacity=16, grow=True) as reopened:
        assert reopened.ivf_search(query, 9, nprobe=16) == reopened.exact(query, 9)


def test_duplicate_centroids(tmp_path):
    """Fewer distinct rows than requested lists is valid."""
    with Catalog(tmp_path, owner="a").create("notes", dim=2) as docs:
        for i in range(6):
            docs.add([1, 1], record_id=str(i))
        assert docs.ivf_search([1, 1], nprobe=16) == docs.exact([1, 1])
        for options in ({"nprobe": 0}, {"nprobe": 17}, {"nlist": True},
                        {"metric": DistanceMetric.MANHATTAN}):
            with pytest.raises(ValueError):
                docs.ivf_search([1, 1], **options)


def test_adaptive_probes(tmp_path):
    """An ambiguous query covers more lists and sparse eligibility still widens."""
    with VecDB(tmp_path, 12, 12, "l2") as db:
        rows = np.eye(12)
        db.add_batch(rows)
        profile = {}

        def search(query, eligible=None):
            return db.ivf_search(query, 1, eligible, nlist=12, nprobe="auto", profile=profile)

        assert search(rows[0]) == db.exact(rows[0], 1)
        assert profile["probed"] == 2
        search(np.zeros(12))
        assert profile["probed"] == 6
        assert search(rows[0], [11]) == db.exact(rows[0], 1, [11])
        assert search(rows[0], []) == []
        assert profile["probed"] == 12
        with pytest.raises(ValueError):
            db.ivf_search(rows[0], nprobe="adaptive")


@pytest.mark.parametrize("space", ["cosine", "l2"])
def test_batched_ranking(tmp_path, space, monkeypatch):
    """Preserve exact ties, filters and tombstones across scoring blocks."""
    rng = np.random.default_rng(37)
    rows = rng.standard_normal((4608, 5), dtype="f")
    rows[::83] = [3, 4, 1, 2, 0]
    query = rows[0]
    with VecDB(tmp_path, 5, len(rows), space, checkpoint_every=10000) as db:
        db.hnsw.index.set_num_threads(1)
        for group in np.split(rows, 36):
            db.add_batch(group)
        db.delete(0)
        db.quarantine({83})
        expected = db.exact(query, 12)
        assert db.ivf_search(query, 12, nprobe=16) == expected
        keep = list(range(0, len(rows), 2))
        filtered = db.exact(query, 22, keep)
        assert db.ivf_search(query, 22, iter(keep * 2), nprobe=16) == filtered
        fetch = db.store.get_batch
        sizes = []

        def observe(ids):
            sizes.append(len(ids))
            return fetch(ids)

        monkeypatch.setattr(db.store, "get_batch", observe)
        assert db.ivf_search(query, 12, nprobe=16) == expected
        assert len(sizes) <= 2 and sum(sizes) == len(rows) - 2
