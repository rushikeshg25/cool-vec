"""Exercise the scale benchmark with small temporary fixtures on CI."""
import json
import sys
from types import SimpleNamespace

import numpy as np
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


def test_local_embeddings(tmp_path, monkeypatch, capsys):
    """Compare profiles on the same held-out arrays, including a partial last batch."""
    rng = np.random.default_rng(5)
    np.save(tmp_path / "train", rng.normal(size=(140, 5)))
    np.save(tmp_path / "test", rng.normal(size=(6, 5)))

    def report(profile):
        monkeypatch.setattr(sys, "argv", ["million", "--rows", "129", "--queries", "4",
                                         "--dataset", str(tmp_path), "--profile", profile])
        million.main()
        return json.loads(capsys.readouterr().out)

    base, tuned = report("baseline"), report("recall")
    for field in ("query_sha256", "vector_fingerprint"):
        assert base["results"][field] == tuned["results"][field]
    assert base["config"]["dim"] == tuned["config"]["dim"] == 5
    assert base["config"]["dataset"] == "npy"
    assert base["config"]["hnsw"]["ef"] == 80
    assert tuned["config"]["hnsw"]["ef"] == 3200
    assert tuned["config"]["ivf_flat"]["nprobe"] == "auto"
    assert tuned["config"]["pq"]["refine"]
    assert tuned["results"]["search"]["exact"]["recall_at_k"] == 1


def test_invalid_embeddings(tmp_path):
    """Reject mismatched arrays and overlapping files before building a graph."""
    args = SimpleNamespace(dataset=tmp_path, rows=4, queries=1, warmup=1, dim=None)
    train, test = tmp_path / "train.npy", tmp_path / "test.npy"
    np.save(train, np.ones((4, 3)))
    for bad in (np.ones((2, 3)), np.ones((3, 4)), np.ones(3), np.ones((3, 3), dtype=int)):
        np.save(test, bad)
        with pytest.raises(ValueError):
            million.workload(args)
    test.unlink()
    test.hardlink_to(train)
    with pytest.raises(ValueError, match="separate"):
        million.workload(args)
