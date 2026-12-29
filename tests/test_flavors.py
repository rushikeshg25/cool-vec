"""Exercise the live teaching examples with a disposable database."""
from pathlib import Path
import re

import pytest
from fastapi.testclient import TestClient

from playground.app import app
from vec_db import VecDB


def test_comparison_control():
    """An icon must never shadow the Compare searches button."""
    markup = Path("playground/static/index.html").read_text("utf8")
    ids = re.findall(r'\bid="([^"]+)"', markup)
    assert ids.count("compare") == 1
    assert len(set(ids)) == len(ids)


@pytest.fixture(name="client")
def local_client():
    """Use the same origin and custom request header as the browser."""
    with TestClient(app, base_url="http://localhost",
                    headers={"x-orbit": "1", "origin": "http://localhost"}) as client:
        yield client


def test_hands_on_example(client):
    """Moving only Crunch changes the top dish and its distance."""
    def search(crunch):
        return client.post("/flavors", json={"vector": [7, 4, 3, crunch]}).json()

    result = search(8)
    assert len(result) == 12
    assert result[0]["name"] == "Korean fried chicken"
    assert result[0]["vector"] == [8, 5, 3, 8]
    assert result[0]["distance"] == pytest.approx(2**0.5)
    assert search(2)[0]["name"] == "Chili ramen"
    assert len({r["id"] for r in result}) == 12


@pytest.mark.parametrize("metric", ["euclidean", "cosine", "dot"])
def test_rank_and_compare(client, metric):
    """Check the actual menu against independent pairwise scores."""
    query = [7, 4, 3, 8]
    payload = {"metric": metric, "vector": query}
    menu = client.post("/flavors", json=payload).json()
    for item in menu:
        row = item["vector"]
        dot = sum(a*b for a, b in zip(query, row))
        norm = (sum(a*a for a in query) * sum(b*b for b in row))**0.5
        expected = {"dot": -dot, "cosine": 1-dot/norm,
                    "euclidean": sum((a-b)**2 for a, b in zip(query, row))**0.5}
        assert item["distance"] == pytest.approx(expected[metric])
    result = client.post("/compare", json=payload).json()
    assert [r["id"] for r in result["exact"]["hits"]] == [r["id"] for r in menu[:5]]
    assert result["count"] == 12 and len(result["graph"]["hits"]) == 5


def test_real_overlap(client):
    """Measure overlap instead of assuming HNSW always succeeds or misses."""
    payload = {"vector": [7, 4, 8, 2], "variations": True}
    for width in (5, 50):
        result = client.post("/compare", json={**payload, "breadth": width}).json()
        exact = {r["id"] for r in result["exact"]["hits"]}
        graph = {r["id"] for r in result["graph"]["hits"]}
        assert result["count"] == 1200 and len(exact) == len(graph) == 5
        assert result["shared"] == len(exact & graph)
        assert result["tied"] == []


def test_equal_scores(client):
    """When all scores are zero, any five dishes form a valid top five."""
    payload = {"vector": [0]*4, "metric": "dot"}
    menu = client.post("/flavors", json=payload).json()
    assert len(menu) == 12
    assert {row["rank"] for row in menu} == {1}
    result = client.post("/compare", json=payload).json()
    exact = {r["id"] for r in result["exact"]["hits"]}
    graph = {r["id"] for r in result["graph"]["hits"]}
    assert result["shared"] == len(exact & graph)
    assert set(result["tied"]) == exact ^ graph


def test_tied_ranks(client):
    """Two dishes at the same heat share second place. The next is fourth."""
    menu = client.post("/flavors", json={"vector": [1, 0, 0, 0], "metric": "dot"}).json()
    assert [row["rank"] for row in menu[:4]] == [1, 2, 2, 4]


def test_tie_does_not_hide_a_miss(client, monkeypatch):
    """Two alternatives tying for fifth cannot replace a missing first place."""
    def skip_first_and_fifth(db, vector, k):
        return db.exact(vector, k, eligible=[4, 5, 1, 7, 8])

    monkeypatch.setattr(VecDB, "search", skip_first_and_fifth)
    result = client.post("/compare", json={"vector": [1, 1, 0, 0], "metric": "dot"}).json()
    assert result["shared"] == 3
    assert len(result["tied"]) == 2
    assert set(result["tied"]) in ({3, 7}, {3, 8})


@pytest.mark.parametrize("path", ["/flavors", "/compare"])
def test_input_checks(client, path):
    """Only accept supported settings and prevent cross-origin requests."""
    for vector in ([1], [-1, 2, 3, 4], [11]*4, [True]*4):
        assert client.post(path, json={"vector": vector}).status_code == 422
    assert client.post(path, json={"metric": "cosine", "vector": [0]*4}).status_code == 422
    assert client.post(path, json={"vector": [1]*4},
                       headers={"origin": "https://example.org"}).status_code == 403


def test_manhattan_menu(client):
    """Changing just the score changes the winner without faking HNSW."""
    payload = {"vector": [4, 4, 3, 8]}
    assert client.post("/flavors", json=payload).json()[0]["name"] == "Double cheeseburger"
    payload["metric"] = "manhattan"
    winner = client.post("/flavors", json=payload).json()[0]
    assert winner["name"] == "Korean fried chicken" and winner["distance"] == 5
    assert client.post("/compare", json=payload).status_code == 422


def test_scorecard(client):
    """The same request can have different winners and multiple ties."""
    winners = client.post("/winners", json={"vector": [4, 4, 3, 8]}).json()
    assert winners["manhattan"][0]["id"] == 0
    assert winners["euclidean"][0]["id"] == 10
    zero = client.post("/winners", json={"vector": [0]*4}).json()
    assert "cosine" not in zero and len(zero["dot"]) == 12


def test_importance(client):
    """Weighted scores match the gap table and the scorecard."""
    payload = {"metric": "weighted", "vector": [7, 4, 3, 8], "weights": [4, 1, 0, 3]}
    rows = client.post("/flavors", json=payload).json()
    for row in rows:
        expected = sum(w*(a-b)**2 for w, a, b in
                       zip(payload["weights"], payload["vector"], row["vector"]))
        assert row["distance"] == pytest.approx(expected**0.5)
    best = client.post("/winners", json=payload).json()["weighted"]
    assert best[0]["id"] == rows[0]["id"]
    assert client.post("/flavors", json={**payload, "weights": [0]*4}).status_code == 422


def test_probing(client):
    """The wider search checks every variation and agrees with the exact scan."""
    payload = {"vector": [7, 4, 8, 2], "strategy": "ivf_flat", "variations": True}
    small = client.post("/compare", json=payload).json()
    large = client.post("/compare", json={**payload, "nprobe": 12}).json()
    assert small["graph"]["candidates"] < large["graph"]["candidates"] == 1200
    assert large["shared"] == 5 and large["graph"]["hits"] == large["exact"]["hits"]
    assert client.post("/compare", json={**payload, "metric": "dot"}).status_code == 422


def test_compression(client):
    """Count actual codebook and code payloads for the large menu."""
    payload = {"vector": [7, 4, 8, 2], "strategy": "pq", "variations": True}
    narrow = client.post("/compare", json=payload).json()
    wide = client.post("/compare", json={**payload, "rerank": 8}).json()
    assert narrow["graph"]["code_bytes"] == 2400
    assert narrow["graph"]["book_bytes"] == 16*4*4
    assert narrow["graph"]["raw_bytes"] == 1200*4*4
    assert wide["shared"] >= narrow["shared"]


@pytest.mark.parametrize("metric", ["hamming", "jaccard"])
def test_switches(client, metric):
    """Five is the inclusive threshold for a flavor to be present."""
    payload = {"vector": [5, 4, 0, 7], "metric": metric}
    rows = client.post("/flavors", json=payload).json()
    assert len(rows) == 12
    for row in rows:
        bits = [int(value >= 5) for value in row["vector"]]
        assert row["bits"] == bits
        diff = sum(a != b for a, b in zip([1, 0, 0, 1], bits))
        union = 2 + bits[1] + bits[2]
        assert row["distance"] == (diff if metric == "hamming" else diff/union)
    winners = client.post("/winners", json=payload).json()[metric]
    assert [r["id"] for r in winners] == [r["id"] for r in rows if r["rank"] == 1]
