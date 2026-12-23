"""Regression tests for HNSW query settings."""
import numpy as np

from vec_db.storage import HNSWIndex


def test_reload(tmp_path):
    """Compare recall on the same graph with a non-default search budget."""
    path = tmp_path / "test.index"
    rows = np.random.default_rng(42).normal(size=(128, 8)).astype("float32")
    rows /= np.linalg.norm(rows, axis=1, keepdims=True)
    graph = HNSWIndex(dim=8, capacity=128, ef=37)
    graph.add_batch(rows, np.arange(len(rows)))
    expected = np.argsort(-(rows @ rows[0]))[:10]
    before = graph.search(rows[0], 10)[0]
    graph.save(path)
    other = HNSWIndex(dim=8, capacity=128, ef=37)
    other.load(path)
    assert other.index.ef == 37
    after = other.search(rows[0], 10)[0]
    np.testing.assert_array_equal(before, after)
    assert len(set(after) & set(expected)) >= 9
