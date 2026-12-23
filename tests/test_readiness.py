"""HTTP failure and restart behavior with an isolated service."""
import errno
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from vec_db.database import db


@pytest.fixture(name="application")
def isolated_app(tmp_path, monkeypatch):
    """Use local SQL, deterministic embeddings and fresh vector storage."""
    monkeypatch.setenv("EMBEDDING_PROVIDER", "demo")
    monkeypatch.setenv("VEC_DB_PATH", str(tmp_path / "data"))
    from main import app  # pylint: disable=import-outside-toplevel
    sql = create_engine(f"sqlite:///{tmp_path}/records.db")
    monkeypatch.setattr(db, "engine", sql)
    monkeypatch.setattr(db, "SessionFactory", sessionmaker(sql))
    yield app
    sql.dispose()


@pytest.mark.parametrize("operation", ["add", "batch", "delete"])
def test_storage_failure(application, monkeypatch, operation):
    """No raw filesystem errors leak. An unavailable engine stays unready."""
    user = {"username": "test", "password": "local-fixture"}
    with TestClient(application) as client:
        assert client.get("/ready").status_code == 200
        client.post("/user/signup", json=user)
        token = client.post("/user/login", data=user).json()["access_token"]
        headers = {"Authorization": "Bearer " + token}
        client.headers.update(headers)
        item = {"text": "test"}
        assert client.post("/vec/add", json=item).json()["id"] == 0

        def fail(*_args):
            raise OSError(errno.ENOSPC, "private path")

        monkeypatch.setattr(application.state.vec_db.wal, "append_group", fail)
        if operation == "delete":
            response = client.delete("/vec/0")
        elif operation == "batch":
            response = client.post("/vec/batch", json={"items": [item]})
        else:
            response = client.post("/vec/add", json=item)
        assert response.status_code == 507
        assert "private path" not in response.text
        assert client.get("/ready").status_code == 503
        assert client.post("/vec/add", json=item).status_code == 503
    with TestClient(application, headers=headers) as client:
        assert client.get("/ready").status_code == 200
        result = client.post("/vec/query", json=item).json()
        assert [row["id"] for row in result] == ([] if operation == "delete" else [0])


def test_slow_database(application, monkeypatch):
    """One slow probe cannot hold the HTTP request indefinitely."""
    with TestClient(application) as client:
        def slow():
            time.sleep(0.25)
            return True

        monkeypatch.setattr("main.READY_TIMEOUT", 0.02)
        monkeypatch.setattr("main.check_metadata", slow)
        assert client.get("/ready").status_code == 503


def test_capacity_and_uncertain_write(application, monkeypatch):
    """Distinguish a preflight rejection from a failed commit response."""
    user = {"username": "test", "password": "local-fixture"}
    with TestClient(application) as client:
        client.post("/user/signup", json=user)
        token = client.post("/user/login", data=user).json()["access_token"]
        client.headers.update({"Authorization": "Bearer " + token})
        store = application.state.vec_db
        with monkeypatch.context() as patch:
            patch.setattr(store.store, "capacity", 0)
            response = client.post("/vec/add", json={"text": "test"})
            assert response.status_code == 507 and "capacity" in response.text
            assert store.count == 0
        assert client.post("/vec/add", json={"text": ""}).status_code == 422
        session_type = db.SessionFactory.class_
        commit = session_type.commit

        def lost_response(session):
            commit(session)
            raise OSError("lost response")

        monkeypatch.setattr(session_type, "commit", lost_response)
        response = client.post("/vec/add", json={"text": "test"})
        assert response.status_code == 503 and "uncertain" in response.text
        assert client.get("/ready").status_code == 200
        assert len(client.post("/vec/query", json={"text": "test"}).json()) == 1
