"""Persistent logical identity independent of physical placement."""
import pytest

from vec_db import Catalog, DistanceMetric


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


def test_pages_and_batches(tmp_path):
    """Stable cursors survive physical changes and remain collection-local."""
    catalog = Catalog(tmp_path, owner="a")
    with catalog.create("notes", dim=2) as docs:
        for key in [1, 0, "0", "a"]:
            docs.add([1, 0], record_id=key)
        page = docs.list_records(limit=2, fields=())
        assert page == {"items": [{"id": "0"}, {"id": "a"}], "next": "a"}
        docs.delete("a")
        docs.replace(1, [0, 1])
        docs.add([1, 0], record_id="A")
        with pytest.raises(ValueError):
            docs.list_records(limit=129)
        with pytest.raises(ValueError):
            docs.get_batch([1]*129)
    catalog.compact("notes")
    with catalog.open("notes") as docs:
        last = docs.list_records(after=page["next"])
        assert [r["id"] for r in last["items"]] == [0, 1] and last["next"] is None
        statements = []
        docs.sql.set_trace_callback(statements.append)
        rows = docs.get_batch([1, "0", 0, "a", 1], fields=["vector"])
        assert len(statements) == 1
        assert rows[0]["vector"].tolist() == rows[4]["vector"].tolist() == [0, 1]
        assert rows[1]["id"] == "0" and rows[2]["id"] == 0 and rows[3] is None
    with Catalog(tmp_path, owner="b").create("notes", dim=2) as docs:
        assert docs.get_batch([1, "0"]) == [None, None]


def test_query_rule(tmp_path):
    """Exact fallback preserves logical IDs and filters."""
    with Catalog(tmp_path, owner="sample").create("food", dim=2, space="l2") as docs:
        docs.add([5, 0], record_id="a")
        docs.add([3, 3], record_id="b", metadata={"tag": "veg"})
        for method in (docs.search, docs.exact, docs.query):
            assert method([0, 0], 1, metric=DistanceMetric.MANHATTAN)[0]["id"] == "a"
            assert method([0, 0], 1)[0]["id"] == "b"
        assert docs.query([0, 0], 1, metric=DistanceMetric.MANHATTAN,
                          where={"tag": "veg"})[0]["id"] == "b"


@pytest.mark.parametrize("method", ["ivf_search", "pq_search"])
def test_candidate_keys(tmp_path, method):
    """A public ID filter follows records across replacement and compaction."""
    catalog = Catalog(tmp_path, owner="a")
    with catalog.create("notes", dim=2) as docs:
        docs.add([1, 0], record_id=1)
        docs.add([0, 1], record_id=0)
        docs.add([1, 1], record_id="1")
        search = getattr(docs, method)
        assert search([1, 0], eligible=[1]) == [{"id": 1, "distance": 0.0}]
        assert search([0, 1], eligible=["1"])[0]["id"] == "1"
        docs.replace(1, [-1, 0])
        docs.delete(0)
        assert not search([1, 0], eligible=[0, "missing"])
        assert search([1, 0], eligible=[1]) == [{"id": 1, "distance": 2.0}]
    catalog.compact("notes")
    with catalog.open("notes") as docs:
        search = getattr(docs, method)
        keys = iter(["missing"] * 256 + [1, 1])
        assert search([-1, 0], eligible=keys) == [{"id": 1, "distance": 0.0}]
        assert not search([1, 0], eligible=[])
        with pytest.raises(ValueError):
            search([1, 0], eligible=[True])
