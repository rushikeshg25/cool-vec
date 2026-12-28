"""HTTP failure and restart behavior with an isolated service."""
import errno
import os
from uuid import uuid4
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from vec_db.database import db


@pytest.fixture(name="application", params=["sqlite", "postgres"])
def isolated_app(tmp_path, monkeypatch, request):
    """Use local SQL, deterministic embeddings and fresh vector storage."""
    monkeypatch.setenv("EMBEDDING_PROVIDER", "demo")
    monkeypatch.setenv("VEC_DB_PATH", str(tmp_path / "data"))
    from main import app  # pylint: disable=import-outside-toplevel
    admin = None
    if request.param == "postgres":
        url = os.getenv("COOL_VEC_TEST_POSTGRES")
        if not url:
            pytest.skip("Set COOL_VEC_TEST_POSTGRES for the PostgreSQL test")
        schema = "api_" + uuid4().hex
        admin = create_engine(url)
        with admin.begin() as conn:
            conn.execute(text(f"CREATE SCHEMA {schema}"))
        sql = create_engine(url, connect_args={"options": f"-c search_path={schema}"})
    else:
        sql = create_engine(f"sqlite:///{tmp_path}/records.db")
    monkeypatch.setattr(db, "engine", sql)
    monkeypatch.setattr(db, "SessionFactory", sessionmaker(sql))
    try:
        yield app
        assert sql.pool.checkedout() == 0
    finally:
        sql.dispose()
        if admin is not None:
            with admin.begin() as conn:
                conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
            admin.dispose()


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


def test_service_rollover(application, monkeypatch):
    """An existing primary keeps its width and SQL IDs across growth."""
    monkeypatch.setenv("VEC_DB_CAPACITY", "1")
    monkeypatch.setenv("VEC_DB_GROW", "false")
    users = []
    with TestClient(application) as client:
        for name in ("alice", "bob"):
            user = {"username": name, "password": "local-fixture"}
            client.post("/user/signup", json=user)
            token = client.post("/user/login", data=user).json()["access_token"]
            users.append({"Authorization": "Bearer " + token})
        assert client.post("/vec/add", headers=users[0], json={"text": "a"}).json()["id"] == 0
        client.delete("/vec/0", headers=users[0])
        assert application.state.vec_db.capacity_info()["remaining"] == 0
    monkeypatch.setenv("VEC_DB_GROW", "true")
    users[1]["Idempotency-Key"] = "restart"
    batch = {"items": [{"text": "b"}, {"text": "c"}]}
    with TestClient(application, headers=users[1]) as client:
        assert client.post("/vec/batch", json=batch).json()["ids"] == [1, 2]
    with TestClient(application) as client:
        assert client.post("/vec/batch", headers=users[1], json=batch).json()["ids"] == [1, 2]
        assert application.state.vec_db.capacity_info()["live"] == 2
        for headers, expected in zip(users, [[], [1, 2]]):
            rows = client.post("/vec/query", headers=headers,
                               json={"text": "b", "ids": [1, 2]}).json()
            assert sorted(m["id"] for m in rows) == expected


def test_failed_insert_retry(application, monkeypatch):
    """SQL rollback leaves neither a visible row nor a receipt."""
    with TestClient(application) as client:
        user = {"username": "alice", "password": "local-fixture"}
        client.post("/user/signup", json=user)
        token = client.post("/user/login", data=user).json()["access_token"]
        client.headers.update({"Authorization": "Bearer " + token, "Idempotency-Key": "k"})

        def fail(_session):
            raise OSError("rollback")

        with monkeypatch.context() as patch:
            patch.setattr(db.SessionFactory.class_, "commit", fail)
            assert client.post("/vec/add", json={"text": "abc"}).status_code == 503
        assert client.post("/vec/query", json={"text": "abc"}).json() == []
        assert client.post("/vec/add", json={"text": "abc"}).json()["id"] == 1
        assert client.post("/vec/query", json={"text": "abc", "max_distance": 0}).json()[0][
            "id"] == 1
