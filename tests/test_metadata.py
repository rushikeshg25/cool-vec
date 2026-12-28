"""Upgrade a pre-index schema without changing its records."""
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from vec_db.index_metadata import upgrade, upgrade_connection


def test_upgrade():
    """Ambiguous mappings abort. The corrected table upgrades idempotently."""
    sql = create_engine("sqlite://")
    with sql.begin() as conn:
        conn.execute(text("CREATE TABLE metadata(user_id integer, vec_id integer)"))
        conn.execute(text("INSERT INTO metadata VALUES (1,3),(2,3)"))
    with pytest.raises(ValueError, match="Duplicate"):
        upgrade(sql)
    assert not inspect(sql).get_indexes("metadata")
    with sql.begin() as conn:
        conn.execute(text("UPDATE metadata SET vec_id=4 WHERE user_id=2"))
    upgrade(sql)
    upgrade(sql)
    assert len(inspect(sql).get_indexes("metadata")) == 2
    with pytest.raises(IntegrityError), sql.begin() as conn:
        conn.execute(text("INSERT INTO metadata VALUES (3,3)"))


@pytest.mark.parametrize("ddl", [
    "INDEX uq_metadata_vec ON metadata(vec_id)",
    "UNIQUE INDEX uq_metadata_vec ON metadata(user_id)",
    "UNIQUE INDEX uq_metadata_vec ON metadata(vec_id) WHERE user_id=1",
    "INDEX ix_metadata_owner_vec ON metadata(vec_id,user_id)",
    "INDEX ix_metadata_owner_vec ON metadata(user_id DESC,vec_id)",
])
def test_drift(ddl, metadata_sql):
    """Refuse conflicting definitions without dropping or rewriting data."""
    conn = metadata_sql
    conn.execute(text("CREATE TABLE metadata(user_id integer,vec_id integer)"))
    conn.execute(text("INSERT INTO metadata VALUES (1,1)"))
    conn.execute(text("CREATE " + ddl))
    with pytest.raises(ValueError, match="Incompatible index"):
        upgrade_connection(conn)
    assert conn.execute(text("SELECT * FROM metadata")).all() == [(1, 1)]
    assert len(inspect(conn).get_indexes("metadata")) == 1


def test_upgraded_constraints(metadata_sql):
    """The migration remains idempotent and rejects two owners of one slot."""
    conn = metadata_sql
    conn.execute(text("CREATE TABLE metadata(user_id integer,vec_id integer)"))
    upgrade_connection(conn)
    upgrade_connection(conn)
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(text("INSERT INTO metadata VALUES (1,1),(2,1)"))


def test_duplicate_legacy(metadata_sql):
    """Duplicate labels must also stop the PostgreSQL upgrade."""
    metadata_sql.execute(text("CREATE TABLE metadata(user_id integer, vec_id integer)"))
    metadata_sql.execute(text("INSERT INTO metadata VALUES (1,3),(2,3)"))
    with pytest.raises(ValueError, match="Duplicate"):
        upgrade_connection(metadata_sql)
    assert not inspect(metadata_sql).get_indexes("metadata")
