"""Exercise session teardown through FastAPI dependencies."""
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from api.auth import create_access_token, get_current_user
from vec_db import get_db
from vec_db.database import Base, db


def test_pool_cleanup(tmp_path, monkeypatch):
    """Return the connection even on an exception or failed authentication."""
    sql = create_engine(f"sqlite:///{tmp_path}/pool.db", pool_size=1,
                        max_overflow=0, pool_timeout=0.1)
    Base.metadata.create_all(sql)
    monkeypatch.setattr(db, "SessionFactory", sessionmaker(sql))
    app = FastAPI()

    @app.get("/")
    def query(fail: bool, session=Depends(get_db)):
        session.execute(text("select 1"))
        if fail:
            raise RuntimeError("test failure")

    @app.get("/private")
    def private(user=Depends(get_current_user)):
        return user.id

    with TestClient(app, raise_server_exceptions=False) as client:
        for _ in range(3):
            assert client.get("/?fail=false").status_code == 200
            assert client.get("/?fail=true").status_code == 500
            assert client.get("/private").status_code == 401
            token = create_access_token({"sub": "absent"})
            headers = {"Authorization": f"Bearer {token}"}
            assert client.get("/private", headers=headers).status_code == 401
            assert sql.pool.checkedout() == 0
    sql.dispose()
