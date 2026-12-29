"""Offline backup tests with real registry and metadata databases."""
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from api.service_store import service_store
from vec_db import Catalog, Metadata, User
from vec_db.backup import export, restore
from vec_db.models import BinaryRow


def test_collection_copy(tmp_path):
    """Preserve the active generation, reserved IDs, segments and pending redo."""
    catalog = Catalog(tmp_path, owner="a")
    source = catalog.directory / "src"
    bundle = tmp_path / "bundle"
    with catalog.create("src", dim=2, capacity=1, grow=True) as docs:
        docs.add([1, 0], record_id="a", metadata={"v": 1})
        with pytest.raises(BlockingIOError):
            export(source, bundle)
    catalog.compact("src")
    with catalog.open("src") as docs:
        docs.replace("a", [0, 1])
        docs.delete(docs.add([1, 0]))
    export(source, bundle)
    restore(bundle, catalog.directory / "copy")
    with catalog.open("copy") as docs:
        assert docs.metadata("a") == {"v": 1}
        assert docs.query([0, 1]) == [{"id": "a", "distance": 0.0}]
        assert docs.add([1, 0]) == 1
    with pytest.raises(FileExistsError):
        restore(bundle, source)
    next(bundle.rglob("vectors.bin")).write_bytes(b"broken")
    with pytest.raises(ValueError, match="damaged"):
        restore(bundle, tmp_path / "bad")
    assert not (tmp_path / "bad").exists()


def test_service_copy(tmp_path, monkeypatch):
    """Keep users and metadata paired without publishing any database URI."""
    monkeypatch.setenv("COOL_VEC_BACKUP_KEY", Fernet.generate_key().decode())
    sql = create_engine("sqlite://")
    target = create_engine("sqlite://")
    path, bundle, copy = (tmp_path / n for n in ["data", "bundle", "copy"])
    identity = {"dimension": 2}
    with service_store(sql, path, identity, capacity=2) as store, Session(sql) as session:
        store.delete(store.add([0, 1]))
        session.add(User(id=1, username="alice", hashed_password="fixture"))
        session.flush()
        session.add(BinaryRow(id="a", user_id=1, dim=9, data=b"\xff\x80"))
        session.add(Metadata(user_id=1, vec_id=store.add([1, 0]), text="tea"))
        session.commit()
    export(path, bundle, sql)
    assert b"fixture" not in (bundle / "data/metadata.enc").read_bytes()
    restore(bundle, copy, target)
    with service_store(target, copy, identity) as store, Session(target) as session:
        assert store.search([1, 0])[0]["id"] == 1
        assert session.query(Metadata).one().user.username == "alice"
        assert store.deleted == {0}
        assert session.get(BinaryRow, "a").data == b"\xff\x80"
