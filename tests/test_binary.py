"""Packed binary search, bit-count units and persistence."""
import sqlite3

import numpy as np
import pytest

from vec_db import BinaryDB, BinaryMetric, binary_distance, get_distance


@pytest.mark.parametrize("dim", [1, 7, 8, 9, 129])
@pytest.mark.parametrize("metric", list(BinaryMetric))
def test_packed(tmp_path, dim, metric):
    """Partial trailing bytes must not enter the distance or leak through get."""
    rows = np.random.default_rng(7).integers(0, 2, (15, dim))
    query = rows[2]
    with BinaryDB(tmp_path, dim) as db:
        assert db.add_batch(rows) == list(range(len(rows)))
        db.delete(2)
        with pytest.raises(IndexError):
            db.get(2)
    with sqlite3.connect(tmp_path / "binary.db") as sql:
        assert sql.execute("SELECT DISTINCT length(data) FROM bits").fetchall() == [((dim+7)//8,)]
    with BinaryDB(tmp_path, dim) as db:
        assert db.get(3) == rows[3].tolist()
        expected = []
        for idx, row in enumerate(rows):
            diff = (row != query).sum()
            union = (row | query).sum()
            distance = diff / max(1, union) if metric == BinaryMetric.JACCARD else diff
            assert get_distance(query, row, metric) == distance
            if idx != 2:
                expected.append((distance, idx))
        assert db.search(query, k=20, metric=metric) == [
            {"id": idx, "distance": score} for score, idx in sorted(expected)]
        assert db.add(query) == len(rows)
        assert db.search(query, eligible=[0, 0, 2])[0]["id"] == 0
    with pytest.raises(ValueError):
        BinaryDB(tmp_path, dim+1)


def test_binary_validation(tmp_path):
    """Empty unions match, invalid groups roll back and dense inputs fail."""
    assert binary_distance([0, 0], [0, 0], "jaccard") == 0
    with BinaryDB(tmp_path, 2) as db:
        for invalid in ([1], [0, 2], [0, -1], [1.0, 0.0], [0, "1"], [[1, 0]]):
            with pytest.raises(ValueError):
                db.add_batch([[1, 1], invalid])
        assert db.search([1, 1]) == []
        assert db.add([0, 0]) == 0
        with pytest.raises(ValueError):
            db.search([1, 1], metric="cosine")
        with pytest.raises(IndexError):
            db.delete(True)
