"""Explicit offline upgrade for existing service metadata."""
from sqlalchemy import select, text
from sqlalchemy.sql.functions import count

from .database import db
from .models import Metadata


def upgrade(engine):
    """Fail before DDL on ambiguous IDs. Never guess which owner should win."""
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("LOCK TABLE metadata IN SHARE ROW EXCLUSIVE MODE"))
        duplicates = (select(Metadata.vec_id).group_by(Metadata.vec_id)
                      .having(count() > 1).limit(1))
        if conn.execute(duplicates).first():
            raise ValueError("Duplicate vector IDs. Resolve ownership before migration")
        for index in sorted(Metadata.__table__.indexes, key=lambda item: item.name):
            index.create(conn, checkfirst=True)


if __name__ == "__main__":
    upgrade(db.engine)
