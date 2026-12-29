"""Input and distance contracts."""
import numpy as np
import pytest
from pydantic import ValidationError

from api.routers.vec import SearchRequest, VecAddRequest
from vec_db import DistanceMetric, VecDB, get_distance


@pytest.mark.parametrize("text", ["", "   ", "a" * 32769])
def test_text(text):
    """Reject invalid requests before embedding."""
    with pytest.raises(ValidationError):
        VecAddRequest(text=text)


@pytest.mark.parametrize("row", [[], [0, 0], [np.nan, 1], [1, np.inf], [0, 1, 2]])
def test_row(engine, row):
    """Neither provider can insert invalid results."""
    with pytest.raises(ValueError):
        engine.add(row)
    assert engine.count == len(engine.hnsw) == 0


@pytest.mark.parametrize("space,metric", [
    ("cosine", DistanceMetric.COSINE), ("ip", DistanceMetric.DOT_PRODUCT),
    ("l2", DistanceMetric.EUCLIDEAN),
])
def test_scores(tmp_path, space, metric):
    """The public score matches exact distance for each index type."""
    db = VecDB(tmp_path, 2, 8, space)
    db.add([1, 2])
    score = db.search([3, 4])[0]["distance"]
    assert score == pytest.approx(get_distance([1, 2], [3, 4], metric), abs=1e-6)
    db.close()


@pytest.mark.parametrize("space,row", [
    ("ip", [0.0001, 0]), ("cosine", [1, 1]), ("l2", [1e-24, 0]),
])
def test_graph_score_precision(tmp_path, space, row):
    """Recompute scores from the returned rows even if native float32 scores round off."""
    with VecDB(tmp_path, 2, 8, space) as db:
        db.add_batch([[0, 1], row])
        query = [0, 0] if space == "l2" else row
        assert db.search(query, 2) == db.exact(query, 2)


@pytest.mark.parametrize("distances", [[0.0, 0.0], np.ones(2, dtype="f")])
def test_graph_shortlist(engine, monkeypatch, distances):
    """Rescore graph hits only, preserving approximate candidate selection."""
    engine.add_batch([[1, 0], [1, 1], [0, 1]])
    monkeypatch.setattr(engine.hnsw, "search", lambda vec, k: ([2, 1], distances))
    assert engine.search([1, 0], 2) == engine.exact([1, 0], 2, eligible=[1, 2])


@pytest.mark.parametrize("space", ["cosine", "l2"])
def test_graph_fast_path(tmp_path, monkeypatch, space):
    """Ordinary separated graph scores need no second trip to the vector file."""
    with VecDB(tmp_path, 2, 8, space) as db:
        db.add_batch([[0, 1], [1, 1]])
        expected = db.exact([1, 0], 2)
        monkeypatch.setattr(db.store, "get_batch", lambda ids: pytest.fail("extra row read"))
        hits = db.search([1, 0], 2)
        assert [h["id"] for h in hits] == [1, 0]
        assert [h["distance"] for h in hits] == pytest.approx(
            [h["distance"] for h in expected], abs=1e-6)


def test_boolean_k(engine):
    """True must never silently request a single search result."""
    for search in (engine.search, engine.exact):
        with pytest.raises(ValueError):
            search([1, 0], k=True)
    with pytest.raises(ValueError):
        engine.filtered_search([1, 0], True, [])
    with pytest.raises(ValidationError):
        SearchRequest(vector=[1, 0], k=True)
