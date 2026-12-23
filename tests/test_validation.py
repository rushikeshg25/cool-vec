"""Input and distance contracts."""
import numpy as np
import pytest
from pydantic import ValidationError

from api.routers.vec import VecAddRequest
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
