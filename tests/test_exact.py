"""Compare bounded exact search against the scalar reference."""
import numpy as np
import pytest

from vec_db import DistanceMetric, get_distance


@pytest.mark.parametrize("metric", list(DistanceMetric))
def test_exact(engine, metric):
    """Filter before ranking and break ties by ID across block boundaries."""
    rows = [[1, 2], [2, 1], [1, 2], [3, 4], [-1, -1]]
    for row in rows:
        engine.add(row)
    query = [1, 2]
    eligible = [4, 2, 3, 0]
    expected = sorted((get_distance(query, rows[i], metric), i) for i in eligible)
    actual = engine.exact(query, 8, eligible, metric=metric, block_size=2)
    assert [r["id"] for r in actual] == [i for _, i in expected]
    np.testing.assert_allclose([r["distance"] for r in actual],
                               [d for d, _ in expected], atol=1e-7)
    assert engine.exact(query, 1, [], metric=metric) == []
    assert engine.exact(query, 1, eligible, exclude=0)[0]["id"] == 2


def test_duplicate_candidates(engine):
    """Repeated or retired labels do not consume distinct result slots."""
    engine.add_batch([[1, 0], [1, 0], [1, 0], [0, 1]])
    engine.delete(2)
    for k in (2, 8):
        ids = iter([1, 1, 2, 0, 0, 1, 3, 3])
        hits = engine.exact([1, 0], k, ids, exclude=3, block_size=2)
        assert [h["id"] for h in hits] == [0, 1]
