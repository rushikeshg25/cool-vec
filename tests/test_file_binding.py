"""Verify primary identity before rebuilding disposable indexes."""
import json
import shutil

import pytest

from vec_db import Catalog, VecDB


@pytest.mark.parametrize("damage", ["swap", "reorder", "duplicate", "remove", "primary"])
def test_segment_identity(tmp_path, damage):
    """Each segment is tied to its position even after deleting the graph."""
    cat = Catalog(tmp_path, owner="test")
    with cat.create("rows", dim=2, capacity=1, grow=True) as rows:
        rows.add_batch([{"vector": [1, i]} for i in range(3)])
        rows.checkpoint()
        path = rows.engine.db_path
    layout = path / "segments.json"
    data = json.loads(layout.read_text("utf8"))
    files = data["files"]
    left, right = (path / name for name in files)
    if damage == "swap":
        first = left.read_bytes()
        left.write_bytes(right.read_bytes())
        right.write_bytes(first)
    elif damage == "reorder":
        files.reverse()
    elif damage == "duplicate":
        files[1] = files[0]
    elif damage == "remove":
        files.pop()
    else:
        with VecDB(tmp_path / "other", 2, 1) as other:
            other.add([0, 1])
            other.checkpoint()
        shutil.copyfile(tmp_path / "other/vectors.bin", path / "vectors.bin")
    layout.write_text(json.dumps(data), encoding="utf8")
    (path / "hnsw.index").unlink()
    with pytest.raises(ValueError):
        cat.compact("rows")
    assert not (path / "hnsw.index").exists()


def test_legacy_adoption(tmp_path):
    """Adopt only on an explicit request, keeping the v2 file intact."""
    from zlib import crc32  # pylint: disable=import-outside-toplevel
    with VecDB(tmp_path, 2, 2) as db:
        db.add([1, 0])
        db.checkpoint()
    wal = tmp_path / "wal.json"
    old = json.dumps(json.loads(json.loads(wal.read_text("utf8"))[0])[:5])
    wal.write_text(json.dumps([old, crc32(old.encode())]), encoding="utf8")
    with pytest.raises(ValueError, match="adopt_legacy"):
        VecDB(tmp_path, 2)
    with VecDB(tmp_path, 2, space="cosine", adopt_legacy=True) as db:
        db.add([0, 1])
    with VecDB(tmp_path, 2, grow=True) as db:
        db.add([1, 1])
    with VecDB(tmp_path, 2) as db:
        assert db.count == 3
