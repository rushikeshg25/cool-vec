"""Bounded quantization error and reranking checks."""
import numpy as np

from experiments.compare_graph import sample
from experiments.precision import encode, ranking


def test_formats():
    """An exhaustive candidate pool makes reranking exact."""
    rows, queries = sample(32, 16)
    coded, scales = encode(rows, "int8")
    assert coded.nbytes + scales.nbytes == 32 * (16 + 4)
    assert np.all(np.abs(coded * scales[:, None] - rows) <= scales[:, None] * 0.501)
    for mode in ("float16", "int8"):
        assert ranking(rows, queries, mode, True)["recall"] == 1
    assert ranking(rows, queries, "float32", False)["recall"] == 1
