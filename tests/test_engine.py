"""Storage smoke tests."""
import weakref

import numpy as np
import pytest

from vec_db import DistanceMetric, VecDB, get_distance


def test_round_trip(engine, tmp_path):
    """Empty search, insertion, retrieval and restart use the same labels."""
    assert engine.search([1, 0]) == []
    assert engine.add([1, 0]) == 0
    assert engine.add([0, 1]) == 1
    assert get_distance(engine.get(0), engine.get(1), DistanceMetric.COSINE) == 1
    engine.close()
    reopened = VecDB(tmp_path, 2, 16)
    try:
        np.testing.assert_array_equal(reopened.get(0), [1, 0])
        assert reopened.search([1, 0], 1)[0]["id"] == 0
    finally:
        reopened.close()


def test_invalid_dimension(engine):
    """A rejected insert cannot consume a slot."""
    with pytest.raises(ValueError):
        engine.add([1])
    assert engine.count == 0


def test_close_releases_graph(engine):
    """A closed handle may stay in scope long after its graph is no longer needed."""
    engine.add([1, 0])
    graph = weakref.ref(engine.hnsw)
    engine.close()
    engine.close()
    assert graph() is None
    with pytest.raises(RuntimeError, match="closed"):
        engine.search([1, 0])
