"""Weighted Euclidean distance across pair, scan and graph fallback."""
import math

import pytest

from vec_db import DistanceMetric, get_distance

METRIC = DistanceMetric.WEIGHTED_EUCLIDEAN


def test_weighted(engine):
    """Changing importance can change the winning row without rebuilding the graph."""
    engine.add_batch([[1, 2], [5, 1], [2, 2]])
    weights = [0, 4]
    assert get_distance([1, 1], [5, 1], METRIC, weights=weights) == 0
    assert get_distance([1, 1], [2, 2], METRIC, weights=[2, 3]) == pytest.approx(math.sqrt(5))
    for method in (engine.exact, engine.search):
        result = method([1, 1], 3, metric=METRIC, weights=weights)
        assert [row["id"] for row in result] == [1, 0, 2]
        assert [row["distance"] for row in result] == [0, 2, 2]
    assert engine.filtered_search([1, 1], 1, [2], METRIC, weights=weights)[0]["id"] == 2
    assert engine.hnsw.space == "cosine"


@pytest.mark.parametrize("weights", [[], [1], [0, 0], [-1, 2], [math.nan, 1], [1, math.inf]])
def test_invalid_weights(engine, weights):
    """Validate weights even for an empty store."""
    with pytest.raises(ValueError):
        engine.exact([1, 2], metric=METRIC, weights=weights)
    with pytest.raises(ValueError):
        get_distance([1, 2], [1, 1], METRIC, weights=weights)
    with pytest.raises(ValueError):
        engine.search([1, 0], metric=DistanceMetric.COSINE, weights=[1, 2])
