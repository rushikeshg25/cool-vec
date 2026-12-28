"""NumPy integer labels remain serializable after mutations."""
import numpy as np
import pytest

from vec_db import VecDB


@pytest.mark.parametrize("grow", [False, True])
@pytest.mark.parametrize("interval", [1, 100])
@pytest.mark.parametrize("dtype", [np.int64, np.uint64])
def test_numpy_retirement(tmp_path, grow, interval, dtype):
    """Both explicit and automatic checkpoints preserve the replacement."""
    with VecDB(tmp_path, 2, 1 if grow else 4, grow=grow, checkpoint_every=interval) as db:
        db.add_batch([[1, 0], [0, 1]])
        for invalid in (True, np.bool_(True), dtype(9)):
            with pytest.raises(IndexError):
                db.delete(invalid)
        db.delete(dtype(1))
        assert db.replace(dtype(0), [1, 1]) == 2
        db.checkpoint()
    with VecDB(tmp_path, 2) as db:
        assert db.deleted == {0, 1}
        assert [r["id"] for r in db.search([1, 1])] == [2]
