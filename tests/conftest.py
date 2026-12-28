"""Keep unit tests independent of service credentials and databases."""
import os
import secrets
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

os.environ.update(DB_URI="sqlite://", GOOGLE_API_KEY="", SECRET_KEY=secrets.token_hex(32))


@pytest.fixture
def engine(tmp_path):
    """Use a private, tiny vector store for each test."""
    from vec_db.storage import VecDB  # pylint: disable=import-outside-toplevel
    database = VecDB(tmp_path, dim=2, capacity=16)
    try:
        yield database
    finally:
        database.close()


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
