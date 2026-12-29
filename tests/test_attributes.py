"""Indexed metadata must preserve the existing JSON comparison rules."""
import pytest

from vec_db import Catalog, attributes


def test_index_backfill(tmp_path):
    """A closed legacy registry can be indexed, compacted and reopened."""
    catalog = Catalog(tmp_path, owner="a")
    with catalog.create("notes", dim=2) as docs:
        docs.add_batch([{"vector": [1, 0], "metadata": {"tag": str(i)}} for i in range(100)])
    with catalog.open("notes") as docs:
        assert not docs.metadata_indexes()
        docs.create_metadata_index("tag")
        docs.create_metadata_index("tag")
        statement, params = attributes.select_candidates({"tag"}, {"tag": "17"})
        plan = docs.sql.execute("EXPLAIN QUERY PLAN " + statement, params).fetchone()
        assert "SEARCH" in plan[-1] and attributes.PREFIX in plan[-1]
        assert len(docs.sql.execute(statement, params).fetchall()) == 1
        docs.replace(17, [0, 1])
        docs.add([1, 1], metadata={"tag": "17"})
        docs.delete(100)
    catalog.compact("notes")
    with catalog.open("notes") as docs:
        assert docs.metadata_indexes() == ["tag"]
        assert docs.query([1, 0], where={"tag": "17"}) == [{"id": 17, "distance": 1.0}]
        docs.drop_metadata_index("tag")
        docs.drop_metadata_index("tag")
        assert not docs.metadata_indexes()
        assert docs.query([1, 0], where={"tag": "17"})[0]["id"] == 17


def test_equivalence(tmp_path):
    """SQLite finds a superset, with Python retaining final type and equality checks."""
    values = [None, False, 0, 0.0, True, 1, 1.0, "1", "tea", "💧", "x\0y",
              2**65, 0.734761871258582, {"n": 0}, [1, True]]
    with Catalog(tmp_path, owner="a").create("notes", dim=2) as docs:
        docs.add([1, 0])
        for value in values:
            docs.add([1, 0], metadata={"A": value, "a": "same"})
        filters = [{"A": value, "a": "same"} for value in values] + [{"A": None}]

        def results():
            return [docs.query([1, 0], k=20, where=where) for where in filters]

        baseline = results()
        docs.create_metadata_index("A")
        assert results() == baseline
        docs.create_metadata_index("a")
        assert docs.metadata_indexes() == ["A", "a"]
        assert results() == baseline
        for name in ("", "a.b", "a'", "1", None):
            with pytest.raises(ValueError):
                docs.create_metadata_index(name)
