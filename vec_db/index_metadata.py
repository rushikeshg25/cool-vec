"""Explicit offline upgrade for existing service metadata."""
from sqlalchemy import inspect, select, text
from sqlalchemy.sql.functions import count

from .database import db
from .models import Metadata


def compatible(conn, index, actual):
    """Compare key order, uniqueness, direction and coverage before any DDL."""
    if (bool(actual["unique"]) != index.unique
            or actual["column_names"] != list(index.columns.keys())
            or actual.get("column_sorting")):
        return False
    options = actual.get("dialect_options", {})
    if any(key.endswith("_where") for key in options):
        return False
    if conn.dialect.name == "sqlite":
        # SQLAlchemy omits SQLite sort directions. Names come from our model.
        rows = conn.exec_driver_sql(f'PRAGMA index_xinfo("{index.name}")')
        return not any(row[3] for row in rows if row[5])
    if conn.dialect.name == "postgresql":
        return conn.scalar(text("""
            SELECT i.indisvalid AND i.indisready AND i.indpred IS NULL
            FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid
            WHERE i.indrelid = 'metadata'::regclass AND c.relname = :name
        """), {"name": index.name})
    return True


def upgrade_connection(conn):
    """Check the entire schema before creating missing indexes in this transaction."""
    if conn.dialect.name == "postgresql":
        conn.execute(text("LOCK TABLE metadata IN SHARE ROW EXCLUSIVE MODE"))
    duplicates = (select(Metadata.vec_id).group_by(Metadata.vec_id)
                  .having(count() > 1).limit(1))
    if conn.execute(duplicates).first():
        raise ValueError("Duplicate vector IDs. Resolve ownership before migration")
    existing = {i["name"]: i for i in inspect(conn).get_indexes("metadata")}
    indexes = sorted(Metadata.__table__.indexes, key=lambda item: item.name)
    for index in indexes:
        if index.name in existing and not compatible(conn, index, existing[index.name]):
            raise ValueError(f"Incompatible index {index.name}. Repair its definition offline")
    for index in indexes:
        if index.name not in existing:
            index.create(conn)


def upgrade(engine):
    """Fail before DDL on ambiguous IDs or incompatible indexes."""
    with engine.begin() as conn:
        upgrade_connection(conn)


if __name__ == "__main__":
    upgrade(db.engine)
