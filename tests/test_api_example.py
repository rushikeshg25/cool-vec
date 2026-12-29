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
        check_request_metrics(client)
        check_binary(client)
    sql.dispose()


def check_binary(client):
    """Run a complete binary lifecycle over authenticated HTTP."""
    url = "/vec/binary"
    for invalid in ([0, 2], [0, True], [0.0, 1], []):
        assert client.post(url, json={"vector": invalid}).status_code == 422
    row = {"vector": [1, 0, 1]}
    idx = client.post(url, json=row).json()["id"]
    client.post(url, json={"vector": [1, 0]}).raise_for_status()
    assert client.get(f"{url}/{idx}").json() == {"id": idx, **row}
    query = {"vector": [1, 0, 0], "metric": "jaccard"}
    assert client.post(url+"/query", json=query).json() == [{"id": idx, "distance": 0.5}]
    client.delete(f"{url}/{idx}").raise_for_status()
    assert client.get(f"{url}/{idx}").status_code == 404
    assert client.post(url+"/query", json=query).json() == []


def check_request_metrics(client):
    """Exercise the public body and query string on an authenticated session."""
    for endpoint in ("/vec/similarity?vec_id=1", "/vec/distance?id1=1&id2=2"):
        assert client.post(endpoint + "&metric=manhattan").status_code == 200
        assert client.post(endpoint + "&metric=typo").status_code == 422
        invalid = endpoint + "&metric=weighted_euclidean&weights=1&weights=2"
        assert client.post(invalid).status_code == 422
    request = {"text": "ice", "metric": "dot_product"}
    assert client.post("/vec/query", json=request).status_code == 200
    weighted = {"text": "ice", "metric": "weighted_euclidean", "weights": [2]*3072}
    assert client.post("/vec/query", json=weighted).status_code == 200
    assert client.post("/vec/query", json={**request, "metric": "typo"}).status_code == 422


def execute(client, item):
    """Render the collection variables and exercise a real route."""
    req = item["request"]
    body = req.get("body", {}).get("raw", "null")
    body = body.replace("{{unitVector}}", json.dumps([1] + [0]*3071))
    result = client.request(req["method"], req["url"].replace("{{baseUrl}}", ""),
                            json=json.loads(body))
    result.raise_for_status()
    return result.json()
