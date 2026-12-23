"""Metadata and vector stores must agree on more than slot numbers."""
import os
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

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


@pytest.fixture(name="metadata_sql", params=["sqlite", "postgres"])
def isolated_schema(request):
    """Create a private schema on an explicitly supplied test server."""
    if request.param == "sqlite":
        with create_engine("sqlite://").connect() as conn:
            yield conn
        return
    url = os.getenv("COOL_VEC_TEST_POSTGRES")
    if not url:
        pytest.skip("Set COOL_VEC_TEST_POSTGRES for the PostgreSQL test")
    with create_engine(url).connect() as conn:
        schema = "pair_" + uuid4().hex
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        conn.execute(text(f"SET LOCAL search_path TO {schema}"))
        yield conn
        conn.rollback()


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
