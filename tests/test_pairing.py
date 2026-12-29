"""Metadata and vector stores must agree on more than slot numbers."""

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from fastapi import HTTPException

from api.routers import binary
from api.routers.vec import reconcile
from api.service_store import service_store
from vec_db import Metadata, User, VecDB
from vec_db.database import Base
from vec_db.models import Dataset


def test_wrong_directory(engine, tmp_path):
    """Slot zero in another store must not inherit an owner's text."""
    sql = create_engine("sqlite://")
    Base.metadata.create_all(sql)
    with Session(sql) as session, VecDB(tmp_path / "other", 2, 16) as other:
        session.add(Dataset(id=1, dataset_id=engine.wal.binding["id"]))
        engine.add([1, 0])
        other.add([0, 1])
        session.add(Metadata(user_id=1, vec_id=0, text="first"))
        session.commit()
        with pytest.raises(RuntimeError, match="dataset"):
            reconcile(session, other)


def test_service_pair(tmp_path, metadata_sql):
    """Check fresh setup, correct restore, mismatched volumes and explicit adoption."""
    provider = {"dimension": 2, "model": "test"}
    path = tmp_path / "store"
    with service_store(metadata_sql, path, provider, capacity=4) as store:
        expected = store.wal.binding["id"]
        with Session(metadata_sql) as session:
            session.add(User(id=1, username="a", hashed_password="fixture"))
            session.flush()
            session.add(Metadata(user_id=1, vec_id=store.add([1, 0]), text="a"))
            session.commit()
    with service_store(metadata_sql, path, provider) as store:
        assert store.get(0).tolist() == [1, 0]
    other = tmp_path / "other"
    with VecDB(other, 2, 4, identity=provider) as different:
        different.add([0, 1])
    for wrong in (other, tmp_path / "empty"):
        with pytest.raises(RuntimeError, match="dataset"):
            with service_store(metadata_sql, wrong, provider):
                pass
        assert not (wrong / "hnsw.index").exists()
    with pytest.raises(RuntimeError, match="dataset"):
        with service_store(create_engine("sqlite://"), path, provider):
            pass
    metadata_sql.execute(text("DELETE FROM vector_dataset"))
    with pytest.raises(RuntimeError, match="Unpaired"):
        with service_store(metadata_sql, path, provider):
            pass
    with service_store(metadata_sql, path, provider, verified_id=expected) as store:
        assert store.count == 1


def test_binary_upgrade(tmp_path, metadata_sql):
    """Adding binary storage preserves dense rows and enforces user boundaries."""
    path = tmp_path / "old"
    Base.metadata.create_all(metadata_sql, tables=[model.__table__
                                                   for model in (Dataset, User, Metadata)])
    with VecDB(path, 2, 3, identity={"dimension": 2}) as store:
        with Session(metadata_sql) as session:
            session.add(Dataset(id=1, dataset_id=store.wal.binding["id"]))
            session.add_all([User(id=i, username=str(i), hashed_password="x") for i in (1, 2)])
            session.flush()
            session.add(Metadata(user_id=1, vec_id=store.add([1, 0]), text="old"))
            session.commit()
    with service_store(metadata_sql, path, {"dimension": 2}) as store, Session(metadata_sql) as sql:
        assert store.get(0).tolist() == [1, 0]
        first, second = sql.get(User, 1), sql.get(User, 2)
        row = binary.Bits(vector=[1, 1, 0])
        key = binary.insert(row, first, sql)["id"]
        query = binary.BitQuery(vector=[1, 1, 0])
        assert not binary.search(query, second, sql)
        other = binary.insert(row, second, sql)["id"]
        assert binary.search(query, second, sql) == [{"id": other, "distance": 0}]
        for route in (binary.read, binary.delete):
            with pytest.raises(HTTPException) as error:
                route(key, second, sql)
            assert error.value.status_code == 404
        assert binary.read(key, first, sql)["vector"] == row.vector
