"""Exercise the scale benchmark with small temporary fixtures on CI."""
import json
import sys
from types import SimpleNamespace

import pytest

from experiments import million


def test_scale_report(monkeypatch, capsys):
    """Cross two batch boundaries, reopen and compare all four strategies."""
    monkeypatch.setattr(sys, "argv", ["million", "--rows", "257", "--queries", "3",
                                     "--dim", "8", "--warmup", "0", "--k", "5"])
    million.main()
    report = json.loads(capsys.readouterr().out)
    assert report["config"]["rows"] == 257
    result = report["results"]
    assert result["index_cache"]["entries"] == 2
    assert result["allocated_bytes"] > 257 * 8 * 4
    assert result["rows_per_second"] > 0
    assert result["restart_seconds"] >= 0 and result["checkpoint_seconds"] >= 0
    assert set(result["search"]) == {"exact", "hnsw", "ivf_flat", "pq"}
    assert result["search"]["exact"]["recall_at_k"] == 1
    for search in result["search"].values():
        assert 0 <= search["recall_at_k"] <= 1
        assert search["underfilled"] == 0
        assert search["qps"] > 0
        times = search["latency_ms"]
        assert 0 <= times["p50"] <= times["p95"] <= times["p99"]


def test_recall():
    """Ignore cold and warm calls, then penalize missing or repeated neighbors."""
    args = SimpleNamespace(warmup=1, k=2)

    def search(query, k):
        return [{"id": idx} for idx in query[:k]]

    expected = [{1, 2}, {3, 4}]
    result, truth = million.measure(search, [[], [], [1, 1], [3, 4]], args, expected)
    assert truth == expected
    assert result["underfilled"] == 1
    assert result["recall_at_k"] == 0.75


def test_invalid_size(monkeypatch):
    """Reject an impossible k before any benchmark data is generated."""
    monkeypatch.setattr(sys, "argv", ["million", "--rows", "2", "--k", "3"])
    with pytest.raises(SystemExit) as error:
        million.main()
    assert error.value.code == 2
