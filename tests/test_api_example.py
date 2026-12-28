"""Execute the HTTP example in the order shipped to Postman."""
import json
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from vec_db.database import db


def test_api_example(tmp_path, monkeypatch):
    """Use fresh demo data without touching a developer database."""
    monkeypatch.setenv("EMBEDDING_PROVIDER", "demo")
    monkeypatch.setenv("VEC_DB_PATH", str(tmp_path / "vectors"))
    monkeypatch.setenv("VEC_DB_CAPACITY", "32")
    from main import app  # pylint: disable=import-outside-toplevel
    sql = create_engine(f"sqlite:///{tmp_path}/demo.db")
    monkeypatch.setattr(db, "engine", sql)
    monkeypatch.setattr(db, "SessionFactory", sessionmaker(sql))
    data = json.loads(Path("docs/postman_collection.json").read_text("utf8"))
    auth, vectors = data["item"]
    signup, login = [item["request"]["body"] for item in auth["item"]]
    with TestClient(app) as client:
        assert client.post("/user/signup", json=json.loads(signup["raw"])).is_success
        form = {p["key"]: p["value"] for p in login["urlencoded"]}
        token = client.post("/user/login", data=form).json()["access_token"]
        client.headers["Authorization"] = "Bearer " + token
        responses = {item["name"]: execute(client, item) for item in vectors["item"]}
        assert responses["Add Vector"]["id"] == 0
        assert responses["Batch"]["ids"] == [1, 2]
        assert {r["id"] for r in responses["Similarity"]} == {1, 2}
        assert [r["id"] for r in responses["Filtered text"]] == [1]
        assert len(responses["Raw vector"]) == 2
        assert client.post("/vec/query", json={"text": "ice", "ids": [0]}).json() == []
    sql.dispose()


def execute(client, item):
    """Render the collection variables and exercise a real route."""
    req = item["request"]
    body = req.get("body", {}).get("raw", "null")
    body = body.replace("{{unitVector}}", json.dumps([1] + [0]*3071))
    result = client.request(req["method"], req["url"].replace("{{baseUrl}}", ""),
                            json=json.loads(body))
    result.raise_for_status()
    return result.json()
