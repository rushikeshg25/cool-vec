"""An index is disposable, the distance metric is persistent."""
import pytest

from vec_db import VecDB


@pytest.mark.parametrize("snapshot", [True, False])
@pytest.mark.parametrize("space", ["cosine", "l2", "ip"])
def test_metric(tmp_path, space, snapshot):
    """Implicit reopen preserves space and conflicts leave files intact."""
    row = [1, 0] if space == "cosine" else [0, 0]
    with VecDB(tmp_path, 2, 3, space) as db:
        db.add(row)
        if snapshot:
            db.checkpoint()
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    other = "l2" if space == "cosine" else "cosine"
    with pytest.raises(ValueError, match="metric"):
        VecDB(tmp_path, 2, space=other)
    assert before == {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    with VecDB(tmp_path, 2) as db:
        assert db.hnsw.space == space
        assert db.search([1, 0]) == db.exact([1, 0])
