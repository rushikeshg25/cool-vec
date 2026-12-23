"""An inspectable single-threaded cosine HNSW experiment."""
import heapq
import json
from pathlib import Path
import random

import numpy as np

from vec_db.storage.files import write_json
from vec_db.storage.vec_store import validate_vector


class Layer:
    """Symmetric adjacency with an insertion-order path to preserve connectivity."""

    def __init__(self):
        self.links = {}
        self.path = {}
        self.last = None

    def connect(self, label, neighbors, degree, distance):
        """Bound degree by pruning the farthest non-path edges at both ends."""
        self.links[label] = set()
        self.path[label] = set()
        if self.last is not None:
            self.path[label].add(self.last)
            self.path[self.last].add(label)
        self.last = label
        for other in set(neighbors) | self.path[label]:
            self.links[label].add(other)
            self.links[other].add(label)
        for node in [label, *sorted(self.links[label])]:
            links = self.links[node]
            while len(links) > degree:
                drop = max(links - self.path[node], key=lambda i, src=node: (distance(src, i), i))
                links.remove(drop)
                self.links[drop].remove(node)

    def search(self, entry, score, breadth):
        """Visit candidates nearest first. Keep a max heap of the best results."""
        frontier = [(score(entry), entry)]
        best = [(-frontier[0][0], -entry)]
        visited = {entry}
        while frontier:
            distance, node = heapq.heappop(frontier)
            if distance > -best[0][0]:
                break
            for neighbor in self.links[node] - visited:
                visited.add(neighbor)
                value = score(neighbor)
                item = (-value, -neighbor)
                if len(best) < breadth or item > best[0]:
                    heapq.heappush(frontier, (value, neighbor))
                    heapq.heappush(best, item)
                    if len(best) > breadth:
                        heapq.heappop(best)
        return sorted((-value, -idx) for value, idx in best)


class PythonHNSW:  # pylint: disable=too-many-instance-attributes
    """Greedy descent above a bounded best-first search layer."""

    def __init__(  # pylint: disable=too-many-arguments
        self, dim, *, m=12, ef=50, construction=64, seed=42
    ):
        if dim < 1 or m < 3 or ef < 1 or construction < m:
            raise ValueError("Invalid graph settings")
        self.config = {"dim": dim, "m": m, "ef": ef, "construction": construction, "seed": seed}
        self.rng = random.Random(seed)
        self.original = {}
        self.unit = {}
        self.layers = []
        self.entry = None

    def _score(self, left, right):
        return 1 - float(self.unit[left] @ self.unit[right])

    def _descend(self, score, stop):
        node = self.entry
        for layer in reversed(self.layers[stop:]):
            while True:
                closest = min(layer.links[node] | {node}, key=lambda i: (score(i), i))
                if node == closest:
                    break
                node = closest
        return node

    def add(self, vector, label):
        """Draw a geometric level, descend and link the best neighbors at each level."""
        if label in self.unit or not isinstance(label, int):
            raise ValueError("Expected a unique integer label")
        row = validate_vector(vector, self.config["dim"], True, snapshot=True)
        self.original[label] = row
        self.unit[label] = row / np.linalg.norm(row)
        degree = self.config["m"]
        level = 0
        while self.rng.random() < 1 / degree:
            level += 1

        def score(other):
            return self._score(label, other)

        start = self._descend(score, level + 1)
        for i in range(min(level, len(self.layers)-1), -1, -1):
            layer = self.layers[i]
            nearest = layer.search(start, score, self.config["construction"])
            start = nearest[0][1]
            layer.connect(label, [n for _, n in nearest[:degree]], degree, self._score)
        while len(self.layers) <= level:
            layer = Layer()
            layer.connect(label, [], degree, self._score)
            self.layers.append(layer)
            self.entry = label

    def search(self, query, k=5):
        """Return (IDs, distances) for up to k live items."""
        if k < 1:
            raise ValueError("k must be positive")
        row = validate_vector(query, self.config["dim"], True)
        unit = row / np.linalg.norm(row)
        if not self.layers:
            return [], []

        def score(node):
            return 1 - float(unit @ self.unit[node])

        start = self._descend(score, 1)
        best = self.layers[0].search(start, score, max(self.config["ef"], k))[:k]
        return [idx for _, idx in best], [distance for distance, _ in best]

    def delete(self, label):
        """Reconstruct the surviving graph in insertion order."""
        if label not in self.unit:
            raise KeyError(label)
        new = PythonHNSW(**self.config)
        for idx, row in self.original.items():
            if idx != label:
                new.add(row, idx)
        self.__dict__.update(new.__dict__)

    def save(self, path):
        """Persist the seed and ordered inputs for deterministic reconstruction."""
        rows = [(i, v.tolist()) for i, v in self.original.items()]
        write_json(Path(path), {"version": 1, "config": self.config, "rows": rows})

    @classmethod
    def load(cls, path):
        """Reconstruct a standalone experiment from a trusted local file."""
        data = json.loads(Path(path).read_text("utf8"))
        if data["version"] != 1:
            raise ValueError("Unknown graph version")
        graph = cls(**data["config"])
        for idx, row in data["rows"]:
            graph.add(row, idx)
        return graph
