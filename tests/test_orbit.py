"""Exercise the disposable atlas and provider boundary without a live credential."""
import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from playground.app import app
from playground.providers import provider


@pytest.mark.parametrize("approximate", [True, False])
def test_atlas(approximate, monkeypatch):
    """Both retrieval paths use zero-based labels and block other origins."""
    monkeypatch.setenv("ORBIT_API_KEY", "placeholder")
    with TestClient(app, base_url="http://localhost") as client:
        response = client.get("/worlds")
        assert "placeholder" not in response.text
        body = {"worlds": response.json()["worlds"], "query": "hot lava",
                "approximate": approximate}
        assert client.post("/explore", json=body).status_code == 403
        headers = {"x-orbit": "1"}
        assert client.post("/explore", json=body,
                           headers={**headers, "origin": "https://example.org"}).status_code == 403
        result = client.post("/explore", json=body, headers=headers).json()
        assert {hit["id"] for hit in result["hits"][:2]} == {6, 7}
        assert result["tokens"] == ["hot", "lava"]
        assert len(result["scores"]) == 24


def test_local_only(monkeypatch):
    """Reject redirects and reorder successful provider output."""
    monkeypatch.setenv("ORBIT_PROXY_PORT", "8317")
    monkeypatch.setenv("ORBIT_PROXY_MODEL", "test")
    embed = provider("Local proxy")
    with patch("playground.providers.HTTPConnection") as connect:
        response = connect.return_value.getresponse.return_value
        response.status = 302
        with pytest.raises(ValueError):
            embed(["red"])
        connect.assert_called_once_with("127.0.0.1", 8317, timeout=15)
        response.status = 200
        response.read.return_value = json.dumps({"data": [
            {"index": 1, "embedding": [2]}, {"index": 0, "embedding": [1]}]})
        assert embed(["red", "blue"]) == [[1], [2]]
        with pytest.raises(ValueError):
            embed(["red"])
    monkeypatch.setenv("ORBIT_PROXY_PORT", "example.org:8317")
    with pytest.raises(ValueError):
        embed(["red"])
