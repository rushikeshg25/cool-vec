"""Explain nearest neighbors using four human-readable dimensions."""
from functools import partial
from math import isclose
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, Field, model_validator

from vec_db import BinaryMetric, DistanceMetric, VecDB
from vec_db.binary import nearest, pack

# Illustrative ratings in the same order as the photos, row by row.
# Each vector is [heat, sweetness, tang, crunch] on a 0–10 scale.
MENU = (
    ("Korean fried chicken", [8, 5, 3, 8]),
    ("Chili ramen", [8, 2, 3, 2]),
    ("Fish tacos", [4, 2, 7, 7]),
    ("Pani puri", [6, 3, 8, 10]),
    ("Dan dan noodles", [9, 3, 2, 4]),
    ("Green papaya salad", [7, 5, 9, 7]),
    ("Lemon meringue pie", [0, 8, 7, 3]),
    ("Blueberry pancakes", [0, 9, 1, 1]),
    ("Strawberry ice cream", [0, 9, 3, 0]),
    ("Margherita pizza", [1, 3, 5, 4]),
    ("Double cheeseburger", [2, 3, 3, 5]),
    ("French fries", [0, 1, 1, 9]),
)
SPACES = {"euclidean": "l2", "cosine": "cosine", "dot": "ip"}
RULES = {"euclidean": DistanceMetric.EUCLIDEAN, "cosine": DistanceMetric.COSINE,
         "dot": DistanceMetric.DOT_PRODUCT, "manhattan": DistanceMetric.MANHATTAN,
         "weighted": DistanceMetric.WEIGHTED_EUCLIDEAN}
TOP = 5
FLAG_THRESHOLD = 5
BINARY = {metric.value for metric in BinaryMetric}


def flags(vector):
    """Interpret each rating of five or above as present."""
    return [int(value >= FLAG_THRESHOLD) for value in vector]


def _binary_menu(vector, metric):
    rows = ((i, pack(flags(row), 4)) for i, (_, row) in enumerate(MENU))
    return nearest(pack(flags(vector), 4), rows, len(MENU), metric)



class Taste(BaseModel, extra="forbid"):
    """The query has exactly the same dimensions and scale as each dish."""
    vector: list[Annotated[int, Field(strict=True, ge=0, le=10)]] = Field(
        min_length=4, max_length=4)
    metric: Literal["euclidean", "cosine", "dot", "manhattan", "weighted",
                    "hamming", "jaccard"] = "euclidean"
    weights: list[Annotated[int, Field(strict=True, ge=0, le=5)]] = Field(
        default_factory=lambda: [1, 1, 1, 3], min_length=4, max_length=4)

    @model_validator(mode="after")
    def check_direction(self):
        """A zero vector has no angle to compare."""
        if not any(self.weights):
            raise ValueError("Raise at least one importance setting.")
        if self.metric == "cosine" and not any(self.vector):
            raise ValueError("Raise at least one slider for cosine similarity.")
        return self


class Comparison(Taste):
    """Only the optional comparison can build a larger scratch index."""
    strategy: Literal["hnsw", "ivf_flat", "pq"] = "hnsw"
    rerank: Literal[1, 8] = 1
    nprobe: int = Field(default=1, ge=1, le=12, strict=True)
    variations: bool = False
    breadth: Literal[5, 50] = 5

    @model_validator(mode="after")
    def check_graph(self):
        """Never present an exact fallback as a graph search."""
        if self.metric not in SPACES:
            raise ValueError("Unsupported search comparison")
        if self.strategy in ("ivf_flat", "pq") and self.metric == "dot":
            raise ValueError("Choose cosine or Euclidean for IVF-Flat and PQ")
        return self


def rank(taste):
    """Keep the original database labels when returning all twelve exact scores."""
    if taste.metric in BINARY:
        hits = _binary_menu(taste.vector, taste.metric)
    else:
        with TemporaryDirectory() as directory:
            with VecDB(directory, 4, len(MENU), SPACES.get(taste.metric, "l2")) as db:
                db.add_batch([vector for _, vector in MENU])
                hits = db.exact(taste.vector, len(MENU), metric=RULES[taste.metric],
                                weights=taste.weights if taste.metric == "weighted" else None)
    positions = {}
    for position, hit in enumerate(hits, 1):
        hit["name"], hit["vector"] = MENU[hit["id"]]
        if taste.metric in BINARY:
            hit["bits"] = flags(hit["vector"])
        hit["rank"] = positions.setdefault(hit["distance"], position)
    return hits


def winners(taste):
    """Run every applicable scoring rule against the same twelve rows."""
    with TemporaryDirectory() as directory:
        with VecDB(directory, 4, len(MENU), "l2") as db:
            db.add_batch([vector for _, vector in MENU])
            result = {}
            for name, metric in RULES.items():
                if name == "cosine" and not any(taste.vector):
                    continue
                hits = db.exact(taste.vector, len(MENU), metric=metric,
                                weights=taste.weights if name == "weighted" else None)
                result[name] = [hit for hit in hits if hit["distance"] == hits[0]["distance"]]
            for name in sorted(BINARY):
                hits = _binary_menu(taste.vector, name)
                result[name] = [hit for hit in hits if hit["distance"] == hits[0]["distance"]]
            return result


def _recipes(variations):
    rows = np.asarray([row for _, row in MENU], dtype="f")
    if not variations:
        return rows
    # Each group of 100 has the same base dish. The fixed seed keeps comparisons fair.
    rows = np.repeat(rows, 100, axis=0)
    jitter = np.random.default_rng(21).uniform(-2, 2, rows.shape)
    return np.clip(rows + jitter, 0, 10).astype("f")


def _measure(search, vector):
    hits = search(vector, TOP)
    samples = []
    for _ in range(9):
        start = perf_counter_ns()
        search(vector, TOP)
        samples.append(perf_counter_ns() - start)
    return {"hits": hits, "ms": median(samples) / 1_000_000}


def _tied_ids(exact, graph, shared):
    """Pair equally good substitutions at the cutoff, one for one."""
    cutoff = exact[-1]["distance"]

    def alternatives(hits):
        return [hit["id"] for hit in hits if hit["id"] not in shared
                and isclose(hit["distance"], cutoff, rel_tol=1e-12, abs_tol=1e-15)]

    pairs = zip(alternatives(exact), alternatives(graph))
    return [label for pair in pairs for label in pair]


def _alternative(db, taste):
    if taste.strategy == "pq":
        index = db.pq_snapshot(parts=2, levels=16)
        search = partial(db.pq_search, parts=2, levels=16, rerank=taste.rerank)
        return {**_measure(search, taste.vector), **index.stats()}
    if taste.strategy == "ivf_flat":
        profile = {}
        search = partial(db.ivf_search, nlist=12, nprobe=taste.nprobe, profile=profile)
        return {**_measure(search, taste.vector), **profile}
    return _measure(db.search, taste.vector)


def compare(taste):
    """Measure both paths on the same index and count shared labels at k=5."""
    rows = _recipes(taste.variations)
    settings = {"m": 4, "ef_construction": 40, "ef": taste.breadth}
    with TemporaryDirectory() as directory:
        with VecDB(directory, 4, len(rows), SPACES[taste.metric], index_settings=settings) as db:
            # Fix insertion order so changing breadth doesn't also change the graph.
            db.hnsw.index.set_num_threads(1)
            for start in range(0, len(rows), 100):
                db.add_batch(rows[start:start+100])
            exact = _measure(db.exact, taste.vector)
            graph = _alternative(db, taste)
            graph_ids = {hit["id"] for hit in graph["hits"]}
            shared = graph_ids.intersection(hit["id"] for hit in exact["hits"])
            # Recheck alternatives outside the timer with the same precision as the scan.
            alternatives = db.exact(taste.vector, TOP, eligible=graph_ids - shared)
    return {"count": len(rows), "strategy": taste.strategy, "exact": exact, "graph": graph,
            "shared": len(shared),
            "tied": _tied_ids(exact["hits"], alternatives, shared)}
