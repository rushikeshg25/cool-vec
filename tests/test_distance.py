"""Compare vectorized scores with independent scalar formulas."""
import math

import numpy as np
import pytest

from vec_db import Catalog, DistanceMetric, get_distance


@pytest.mark.parametrize("dim", [1, 128, 768, 3072])
def test_numeric_agreement(dim):
    """Keep sign, units and float64 accuracy for float32 inputs."""
    a, b = np.random.default_rng(7).normal(size=(2, dim)).astype("f")
    x, y = a.tolist(), b.tolist()
    dot = sum(i*j for i, j in zip(x, y))
    cosine = 1 - dot / (math.hypot(*x) * math.hypot(*y))
    for metric, expected in [(DistanceMetric.COSINE, cosine),
                             (DistanceMetric.EUCLIDEAN, math.dist(x, y)),
                             (DistanceMetric.MANHATTAN, sum(abs(i-j) for i, j in zip(x, y))),
                             (DistanceMetric.DOT_PRODUCT, -dot)]:
        assert get_distance(a, y, metric) == pytest.approx(expected, abs=1e-10, rel=1e-10)


def test_zero_norm():
    """Zero vectors are valid for Euclidean distance only among these examples."""
    assert get_distance([0], [2], DistanceMetric.EUCLIDEAN) == 2
    with pytest.raises(ValueError, match="nonzero"):
        get_distance([0], [2], DistanceMetric.COSINE)


@pytest.mark.parametrize("dim", [3, 3072])
def test_cosine_endpoints(tmp_path, dim):
    """Exactly collinear vectors alone meet an inclusive zero cutoff."""
    x = np.arange(1, dim+1, dtype="f")
    close = x.copy()
    close[0] = np.nextafter(x[0], np.float32(2))
    with Catalog(tmp_path, owner="a").create("test", dim=dim, capacity=4) as docs:
        for y in [x, 3*x, -x, close]:
            docs.add(y)
        assert [m["id"] for m in docs.query(x, max_distance=0)] == [0, 1]
        assert docs.exact(x)[-1]["distance"] == 2
        assert docs.exact(x)[2]["distance"] == get_distance(x, close, DistanceMetric.COSINE) > 0
