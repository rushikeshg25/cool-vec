"""Only compatible secondary indexes may survive a restart."""
from unittest.mock import patch

import pytest

from vec_db import Catalog, VecDB
from vec_db.backup import export, restore


@pytest.mark.parametrize("kind", ["pq", "ivf"])
@pytest.mark.parametrize("space", ["cosine", "l2"])
def test_reload(tmp_path, kind, space):
    """Reuse a valid snapshot, rebuild corruption and reject different visibility."""
    query = [1, 2, 3]
    method = kind + "_search"
    with VecDB(tmp_path, 3, 16, space) as db:
        db.add_batch([query, [3, 2, 1], [1, 0, 0]])
        expected = getattr(db, method)(query)
        db.checkpoint()
    file, = tmp_path.glob("secondary-*.npz")
    original = file.read_bytes()
    with VecDB(tmp_path, 3) as db, patch("vec_db.storage." + kind + ".train",
                                        side_effect=AssertionError("unexpected training")):
        assert getattr(db, method)(query) == expected
    file.write_bytes(original[:100])
    with VecDB(tmp_path, 3) as db:
        assert getattr(db, method)(query) == expected
        assert file.stat().st_size > 100
    with VecDB(tmp_path, 3, defer_index=True) as db:
        db.quarantine({0})
        assert {r["id"] for r in getattr(db, method)(query)} == {1, 2}


def test_archive_lifecycle(tmp_path):
    """Backup and compaction accept only known secondary cache filenames."""
    catalog = Catalog(tmp_path, owner="a")
    with catalog.create("docs", dim=2) as docs:
        docs.add([1, 2])
        docs.pq_search([1, 2])
        docs.ivf_search([1, 2])
    export(catalog.directory / "docs", tmp_path / "backup")
    restore(tmp_path / "backup", catalog.directory / "copy")
    catalog.compact("docs")
    for name in ("docs", "copy"):
        with catalog.open(name) as docs:
            assert docs.pq_search([1, 2]) == docs.ivf_search([1, 2]) == docs.exact([1, 2])
