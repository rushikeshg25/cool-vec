"""Bind service metadata to a specific physical dataset before serving."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from vec_db import VecDB
from vec_db.database import Base, db
from vec_db.models import BinaryRow, Dataset, Metadata, User
from vec_db.storage.secondary import DEFAULT_CACHE_BYTES
from vec_db.storage.wal import position
from .routers.vec import reconcile


def preflight(session, path, verified_id):
    """Reject mismatches before initialization, replay or graph writes."""
    tables = set(inspect(session.connection()).get_table_names())
    wal = path / "wal.json"
    values = position(wal) if wal.is_file() else []
    disk = values[5]["id"] if len(values) == 6 else None
    bound = (session.query(Dataset.dataset_id).scalar()
             if Dataset.__tablename__ in tables else None)
    if bound is not None:
        if bound != disk or not {"metadata", "users"} <= tables:
            raise RuntimeError("Vector dataset mismatch or incomplete schema")
        return bound
    if verified_id and disk == verified_id and {"metadata", "users"} <= tables:
        return disk
    if verified_id or wal.exists() or (path / "vectors.bin").exists() or any(
            model.__tablename__ in tables and session.query(model.id).first()
            for model in (Metadata, User, BinaryRow)):
        raise RuntimeError("Unpaired dataset. Verify the backup before adoption")
    return None


def storage_settings():
    """Read conservative service defaults before opening any database."""
    capacity = int(os.getenv("VEC_DB_CAPACITY", "100000"))
    grow = os.getenv("VEC_DB_GROW", "false").lower()
    if not 1 <= capacity <= 2**31 - 1 or grow not in ("true", "false"):
        raise ValueError("Invalid VEC_DB_CAPACITY or VEC_DB_GROW")
    budget = int(os.getenv("VEC_DB_INDEX_CACHE_BYTES", str(DEFAULT_CACHE_BYTES)))
    if budget < 0:
        raise ValueError("Invalid VEC_DB_INDEX_CACHE_BYTES")
    return {"capacity": capacity, "grow": grow == "true", "index_cache_bytes": budget}


@contextmanager
def service_store(  # pylint: disable=too-many-arguments
    sql, path, identity, *, capacity=100_000, verified_id=None, grow=False,
    index_cache_bytes=DEFAULT_CACHE_BYTES,
):
    """Only initialize both sides automatically for a fresh installation."""
    path = Path(path)
    with Session(sql) as session:
        expected = preflight(session, path, verified_id)
    with VecDB(path, dim=identity["dimension"], capacity=capacity,
               space="cosine", identity=identity, defer_index=True, grow=grow,
               index_cache_bytes=index_cache_bytes) as store:
        actual = store.wal.binding["id"]
        if expected != actual and (expected is not None or not store.store.created):
            raise RuntimeError("Vector dataset changed during startup")
        Base.metadata.create_all(sql)
        with Session(sql) as session:
            if session.get(Dataset, 1) is None:
                session.add(Dataset(id=1, dataset_id=actual))
                session.flush()
            reconcile(session, store)
            session.commit()
        yield store


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--verified-id", required=True)
    args = parser.parse_args()
    provider = json.loads((args.path / "embedding.json").read_text("utf8"))
    with service_store(db.engine, args.path, provider, verified_id=args.verified_id):
        print("Verified dataset binding")
