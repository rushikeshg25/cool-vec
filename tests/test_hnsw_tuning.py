"""Search breadth can change without touching graph construction."""
from unittest.mock import patch

import pytest

from vec_db import VecDB


def test_tune_and_reopen(tmp_path):
    """Use the narrowest passing effort, retain it through rebuild, then reopen cheaply."""
    with VecDB(tmp_path, 2, 8, index_settings={"ef": 40}) as db:
        db.add_batch([[1, 0], [0, 1], [1, 1]])
        result = db.tune_hnsw(iter([[1, 0], [0, 1]]), k=1, target=1, efforts=[32, 16, 16])
        assert result == {"ef": 16, "met_target": True, "recall": {16: 1}}
        db.delete(2)
        assert db.hnsw.index.ef == 16
        db.checkpoint()
    with patch.object(VecDB, "_rebuild", side_effect=AssertionError("unexpected rebuild")):
        with VecDB(tmp_path, 2, index_settings={"ef": 16}) as db:
            assert db.hnsw.index.ef == 16
            assert db.search([1, 0], 1)[0]["id"] == 0
    with VecDB(tmp_path, 2, index_settings={"ef": 16, "m": 16}) as db:
        assert db.last_rebuild_ms is not None


def test_tuning_restores_effort(engine, monkeypatch):
    """A miss or a failed calibration leaves the original ef in place."""
    engine.add([1, 0])
    original = engine.hnsw.ef
    monkeypatch.setattr(engine, "search", lambda *_: [])
    result = engine.tune_hnsw([[1, 0]], k=1, efforts=[4, 8])
    assert result == {"ef": original, "met_target": False, "recall": {4: 0, 8: 0}}
    assert engine.hnsw.index.ef == original
    with patch.object(engine, "search", side_effect=ValueError("test")):
        with pytest.raises(ValueError, match="test"):
            engine.tune_hnsw([[1, 0]], k=1)
    assert engine.hnsw.index.ef == original


def test_invalid_tuning(engine):
    """Refuse empty inputs and misleading targets."""
    engine.add([1, 0])
    for settings in ({"efforts": []}, {"efforts": [True]}, {"target": 0}, {"target": 1.1}):
        with pytest.raises(ValueError):
            engine.tune_hnsw([[1, 0]], k=1, **settings)
    with pytest.raises(ValueError):
        engine.tune_hnsw([], k=1)
    with pytest.raises(ValueError):
        engine.tune_hnsw([[1, 0]], k=2)
