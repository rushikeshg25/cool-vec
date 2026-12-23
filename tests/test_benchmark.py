"""Smoke check the benchmark contract."""
from types import SimpleNamespace

from benchmark import run


def test_filtered_run(tmp_path):
    """Exercise a selective filter and a partial final checkpoint."""
    args = SimpleNamespace(rows=30, dim=8, queries=5, seed=42, warmup=2, k=5,
                           ef=50, stride=3, interval=11)
    result = run(args, tmp_path)
    assert 0.9 <= result["recall_at_k"] <= 1
    assert result["payload_write_amplification"] > 2
    assert result["latency_ms"]["p50"] <= result["latency_ms"]["p99"]
