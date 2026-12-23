"""Publication and ID invariants during compaction."""
import pytest

from vec_db import Catalog
from vec_db.storage.files import write_json


@pytest.mark.parametrize("stage", ["copy", "checkpoint", "before", "after", "success"])
def test_generations(tmp_path, monkeypatch, stage):
    """A failed switch leaves either complete generation readable."""
    catalog = Catalog(tmp_path, owner="alice")
    with catalog.create("docs", dim=2, capacity=2, grow=True) as records:
        records.add([1, 0], record_id="removed")
        records.add([0, 1], metadata={"tag": "test"})
        records.add([1, 1], record_id="kept")
        records.delete("removed")
        with pytest.raises(RuntimeError, match="locked"):
            catalog.compact("docs")

    def fail(*args):
        if stage == "after":
            write_json(*args)
        raise OSError("simulated interruption")

    if stage == "success":
        result = catalog.compact("docs")
        assert result["after_bytes"] > 0
    else:
        target = {"copy": "vec_db.compaction.copy_live",
                  "checkpoint": "vec_db.records.Collection.checkpoint"}
        with monkeypatch.context() as patch:
            patch.setattr(target.get(stage, "vec_db.compaction.write_json"), fail)
            with pytest.raises(OSError):
                catalog.compact("docs")
    with catalog.open("docs") as records:
        assert records.get(0).tolist() == [0, 1]
        assert records.metadata(0) == {"tag": "test"}
        assert records.search([1, 1], 1)[0]["id"] == "kept"
        assert records.add([-1, 0]) == 1
        with pytest.raises(KeyError):
            records.get("removed")
        with pytest.raises(ValueError, match="Duplicate"):
            records.add([0, 1], record_id="removed")
        if stage in {"after", "success"}:
            assert records.engine.count == 3
    assert Catalog(tmp_path, owner="bob").names() == []
