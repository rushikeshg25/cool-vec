"""Graph construction and deterministic recovery."""
import numpy as np
import pytest

from experiments.graph import PythonHNSW


def test_layers(tmp_path):
    """At full breadth a connected graph agrees with exhaustive cosine ranking."""
    graph = PythonHNSW(8, m=5, ef=80)
    assert graph.search([1] * 8) == ([], [])
    rows = np.random.default_rng(6).normal(size=(80, 8)).astype("f")
    rows /= np.linalg.norm(rows, axis=1, keepdims=True)
    for idx, row in enumerate(rows):
        graph.add(row, idx)
    assert len(graph.layers) > 1
    for level, layer in enumerate(graph.layers):
        for label, neighbors in layer.links.items():
            assert label not in neighbors and len(neighbors) <= 5
            assert not level or label in graph.layers[level - 1].links
            assert all(label in layer.links[n] for n in neighbors)
    assert graph.search(rows[1], 10)[0] == np.argsort(-(rows @ rows[1]))[:10].tolist()
    graph.delete(1)
    with pytest.raises(ValueError):
        graph.add(rows[0], 0)
    assert 1 not in graph.search(rows[1], 100)[0]
    graph.save(tmp_path / "graph.json")
    restored = PythonHNSW.load(tmp_path / "graph.json")
    assert restored.search(rows[1]) == graph.search(rows[1])
    assert [layer.links for layer in restored.layers] == [layer.links for layer in graph.layers]
