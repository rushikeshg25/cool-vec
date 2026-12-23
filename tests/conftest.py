"""Keep unit tests independent of service credentials and databases."""
import os
import secrets

import pytest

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
