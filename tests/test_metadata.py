"""Upgrade a pre-index schema without changing its records."""
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from vec_db.index_metadata import upgrade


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
