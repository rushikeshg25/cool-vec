"""Persistent logical identity independent of physical placement."""
import pytest

from vec_db import Catalog


def test_logical_ids(tmp_path):
    """IDs remain stable across a physical move, deletion and restart."""
    catalog = Catalog(tmp_path, owner="alice")
    with catalog.create("notes", dim=2) as records:
        assert records.add([1, 0], record_id="a", metadata={"topic": "tea"}) == "a"
        assert records.add([0, 1]) == 0
        with pytest.raises(ValueError, match="Duplicate"):
            records.add([1, 0], record_id="a")
        records.replace("a", [-1, 0])
        assert records.search([-1, 0], 1)[0]["id"] == "a"
        records.delete(0)
    with catalog.open("notes") as records:
        assert records.metadata("a") == {"topic": "tea"}
        assert records.get("a").tolist() == [-1, 0]
        assert records.add([0, 1]) == 1
        with pytest.raises(KeyError):
            records.get(0)
        with pytest.raises(ValueError, match="Duplicate"):
            records.add([1, 0], record_id=0)


def test_predicates(tmp_path):
    """An eligible row can rank outside the global top k."""
    with Catalog(tmp_path, owner="sample").create("docs", dim=2) as docs:
        docs.add([1, 0], metadata={"tag": "tea"})
        docs.add([0, 1], metadata={"tag": "milk"}, record_id="milk")
        assert docs.query([1, 0], 1, where={"tag": "milk"})[0]["id"] == "milk"
        assert not docs.query([1, 0], 1, where={"tag": "milk"}, max_distance=0)


@pytest.mark.parametrize("reverse", [False, True])
def test_mixed_ids(tmp_path, reverse):
    """Caller IDs win regardless of batch position and failures roll back."""
    catalog = Catalog(tmp_path, owner="a")
    row = {"vector": [1, 2]}
    zero = {**row, "record_id": 0}
    with catalog.create("notes", dim=2) as records:
        rows = [row, zero, {**row, "record_id": "0"}]
        step = -1 if reverse else 1
        assert records.add_batch(rows[::step]) == [1, 0, "0"][::step]
        records.delete(0)
        for invalid in ([row, zero], [{**zero, "record_id": 2}]*2):
            with pytest.raises(ValueError, match="Duplicate"):
                records.add_batch(invalid)
    with catalog.open("notes") as records:
        assert records.engine.count == 3
        assert records.add([2, 1]) == 2


def test_json_types(tmp_path):
    """Nested values retain their JSON types after reopening."""
    catalog = Catalog(tmp_path, owner="a")
    with catalog.create("notes", dim=2) as records:
        bad = {"items": [{1: True, "1": False}]}
        with pytest.raises(ValueError):
            records.add([1, 0], metadata=bad)
        with pytest.raises(ValueError):
            records.add_batch([{"vector": [1, 0]}, {"vector": [1, 0], "metadata": bad}])
        assert not records.engine.count
        for value in (False, 0, None):
            records.add([1, 0], metadata={"x": [{"v": value}]})
        records.add([1, 0])
    with catalog.open("notes") as records:
        for i, value in enumerate([False, 0.0, None]):
            assert [r["id"] for r in records.query([1, 0], where={"x": [{"v": value}]})] == [i]


def test_ranked_lookup_count(tmp_path):
    """No attribute scan and one key lookup per block, preserving ties."""
    with Catalog(tmp_path, owner="a").create("notes", dim=2) as docs:
        keys = [str(i) if i % 2 else i for i in range(257)]
        for start in range(0, len(keys), 128):
            docs.add_batch([{"record_id": key, "vector": [1, 0]}
                            for key in keys[start:start+128]])
        statements = []
        docs.sql.set_trace_callback(statements.append)
        assert [m["id"] for m in docs.query([1, 0], 257, where={})] == keys
        assert len(statements) == 2
        assert all("attrs" not in stmt for stmt in statements)
