"""Layout normalization and mapped data lifetimes."""
import numpy as np

from vec_db.storage import HNSWIndex


def test_strides(engine):
    """Mutating a caller buffer or returned copy cannot change the mapped row."""
    view = np.array([1, 7, 0, 8], dtype=np.float32)[::2]
    for row in ([1, 0], view, view.copy()):
        engine.add(row)
        assert engine.search(row, 1)[0]["distance"] == 0
    view[:] = 7
    result = engine.get(0)
    result[:] = 9
    batch = engine.get_batch([0, 1, 2])
    engine.close()
    np.testing.assert_array_equal(batch, [[1, 0]] * 3)


def test_batch_layouts():
    """Accept non-contiguous arrays and lists in the native batch wrapper."""
    for matrix in ([[1, 0], [0, 1]], np.eye(2).T, np.eye(2, dtype="f")):
        graph = HNSWIndex(2, 3)
        graph.add_batch(matrix, np.arange(2))
        assert graph.search([0, 1], 1)[0][0] == 1
