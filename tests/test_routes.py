"""Route contracts with real SQL metadata and an isolated vector store."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from api.routers import vec
from vec_db import Metadata, User
from vec_db.database import Base


@pytest.fixture(name="records")
def sample_records(engine):
    """The nearest other row belongs to a different user."""
    sql = create_engine("sqlite://")
    Base.metadata.create_all(sql)
    with Session(sql) as session:
        alice, bob = [User(username=name, hashed_password="fixture") for name in ("a", "b")]
        session.add_all([alice, bob])
        session.flush()
        for owner, row in [(alice, [1, 0]), (bob, [1, 0]), (alice, [0, 1])]:
            idx = engine.add(row)
            session.add(Metadata(user_id=owner.id, vec_id=idx, text=str(idx)))
        session.commit()
        yield SimpleNamespace(user=alice, db=session, store=engine)
    sql.dispose()


def test_ownership(records):
    """Check both operands and select eligible neighbors before limiting k."""
    args = (records.user, records.db, records.store)
    for pair in [(0, 1), (1, 0), (0, 99)]:
        with pytest.raises(HTTPException) as error:
            vec.calculate_distance(*pair, *args)
        assert error.value.status_code == 404
    assert vec.calculate_distance(0, 2, *args)["distance"] == 1
    with pytest.raises(HTTPException) as error:
        vec.get_k_similar_vectors(1, 1, *args)
    assert error.value.status_code == 404
    for k in (1, 5):
        matches = vec.get_k_similar_vectors(0, k, *args)
        assert matches == [{"id": 2, "text": "2", "distance": 1.0}]


def test_delete(records, tmp_path):
    """Removed records stay unavailable across reopen."""
    from vec_db import VecDB  # pylint: disable=import-outside-toplevel
    args = (records.user, records.db, records.store)
    vec.remove_vector(2, *args)
    with pytest.raises(HTTPException) as error:
        vec.remove_vector(2, *args)
    assert error.value.status_code == 404
    assert not vec.get_k_similar_vectors(0, 2, *args)
    records.store.close()
    reopened = VecDB(tmp_path, 2, 16)
    with pytest.raises(IndexError):
        reopened.get(2)
    with pytest.raises(IndexError):
        reopened.get_batch([0, 2])
    for search in (reopened.search, reopened.exact):
        assert {row["id"] for row in search([0, 1])} == {0, 1}
    reopened.close()
