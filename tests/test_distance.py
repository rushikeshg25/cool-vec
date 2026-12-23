"""Compare vectorized scores with independent scalar formulas."""
import math

import numpy as np
import pytest

from vec_db import DistanceMetric, get_distance


@pytest.mark.parametrize("dim", [1, 128, 768, 3072])
def test_numeric_agreement(dim):
    """Keep sign, units and float64 accuracy for float32 inputs."""
    a, b = np.random.default_rng(7).normal(size=(2, dim)).astype("f")
    x, y = a.tolist(), b.tolist()
    dot = sum(i*j for i, j in zip(x, y))
    cosine = 1 - dot / (math.hypot(*x) * math.hypot(*y))
    for metric, expected in [(DistanceMetric.COSINE, cosine),
                             (DistanceMetric.EUCLIDEAN, math.dist(x, y)),
                             (DistanceMetric.DOT_PRODUCT, -dot)]:
        assert get_distance(a, y, metric) == pytest.approx(expected, abs=1e-10, rel=1e-10)


def test_zero_norm():
    """Zero vectors are valid for Euclidean distance only among these examples."""
    assert get_distance([0], [2], DistanceMetric.EUCLIDEAN) == 2
    with pytest.raises(ValueError, match="nonzero"):
        get_distance([0], [2], DistanceMetric.COSINE)
