[Docs](../README.md) / [Project guide](README.md)

# 5. How a search can miss the nearest neighbor

**Choose what “close” means first. Then decide how much work to spend
finding it.** A distance rule is a **metric**. A method such as IVF-Flat
chooses which rows get scored. Changing either choice can change the winner,
for different reasons.

## First choose a metric

Imagine the request `[2, 1]` and two possible drinks, A `[4, 2]` and
B `[2, 2]`. A has the requested proportions at twice the intensity.
B is closer to the requested ratings.

| Rule | Distance to A | Distance to B | Winner |
| --- | ---: | ---: | --- |
| Euclidean, straight-line gap | √5 | 1 | B |
| Cosine, difference in direction | 0 | about 0.0513 | A |
| Negative dot product, reward large aligned values | −10 | −6 | A |

These are all exact answers. Divide the dot product by the product of
the two vector lengths to get cosine **similarity**. Subtract the similarity
from 1 to get cosine **distance**. For B this gives `1 − 6 / √40 ≈ 0.0513`.
A points in exactly the requested direction, so its distance is zero
even though both ratings doubled. See [all seven scoring rules](../search.md#metrics).

## Hold the metric fixed and change the search

Use one dimension so every distance is a gap on a number line. Six
records have values `0, 0, 0, 4, 6, 10`. Slots 0 through 2 have the same
value and different IDs. The query is **4.75**. Slot 3, with value 4,
wins by a distance of 0.75. Slot 4, with value 6, is 1.25 away.

Run this experiment after [setup](../README.md#set-up-once). The small
settings deliberately expose how the shortcuts work.

```sh
uv run --frozen python - <<'PY'
from tempfile import TemporaryDirectory
from vec_db import VecDB

with TemporaryDirectory() as root:
    with VecDB(root, dim=1, space="l2", capacity=6) as db:
        db.add_batch([[0], [0], [0], [4], [6], [10]])
        q = [4.75]
        print("exact", db.exact(q, k=1))
        for probes in (1, 2):
            profile = {}
            hits = db.ivf_search(q, k=1, nlist=2, nprobe=probes, profile=profile)
            print("IVF", probes, hits, profile["candidates"])
        for size in (1, 4):
            hits = db.pq_search(q, k=1, levels=1, rerank=size)
            print("PQ", size, hits)
PY
```

```text
exact [{'id': 3, 'distance': 0.75}]
IVF 1 [{'id': 4, 'distance': 1.25}] 2
IVF 2 [{'id': 3, 'distance': 0.75}] 6
PQ 1 [{'id': 0, 'distance': 4.75}]
PQ 4 [{'id': 3, 'distance': 0.75}]
```

### IVF-Flat can look in the wrong group

An **inverted file** maps a group to a list of row numbers. The engine
learns groups using **k-means**. It assigns rows to their nearest center,
replaces each center with the mean of its assigned rows and repeats.
The fitted groups here are easy to check.

| Values in group | Mean, called the centroid | Gap from 4.75 to centroid |
| --- | ---: | ---: |
| 0, 0, 0, 4 | 1 | 3.75 |
| 6, 10 | 8 | 3.25 |

The nearest **center** is 8. With one probe, the engine checks the two
rows in that group. It has enough rows to fill `k=1`, so it stops. The
nearest **row** is across the boundary in the other group. Probing both
lists checks all six rows and finds slot 3. The final number on each
IVF output line counts the original rows scored.

### Product quantization can give different rows the same code

**Product quantization (PQ)** splits a vector into parts. Each part gets a
small table of representative values called a **codebook**. A row stores
the number of the closest entry for each part. A query can look up scores
for those codes before fetching the original rows.

Here we have one part and deliberately allow only one entry. Every row
gets the same code. The estimates tie, so the lowest slot enters a
one-row shortlist. Its exact score is 4.75. With `rerank=4` and `k=1`,
slots 0 through 3 enter the shortlist. Rescoring the originals now finds
the winner. Raising `levels` can also make the estimates more informative.

### HNSW can follow a different route

A **Hierarchical Navigable Small World** graph links nearby rows. A search
uses sparse upper layers to move far and denser lower layers to explore a
neighborhood. It keeps promising alternatives as it goes. With a narrow
search it can stop before reaching the best row.

Imagine a single layer with four rows. The numbers in parentheses are
their distances to the query. Start at slot 0. An edge means the search
can move between those two slots.

```text
slot 1 (0.20) ── slot 0 (1.00) ── slot 2 (0.30) ── slot 3 (0.05)
```

- Keep only one promising row. Slot 1 beats slot 2, so the search explores
  slot 1. Its only link goes back to the start. Slot 3 stays undiscovered.
- Keep two. The search can also explore slot 2. From there it discovers
  slot 3, the closest row in the entire graph.

You can run this exact step with the repository's [experimental Python
graph](../../experiments/graph.py). We supply the links and distances
to isolate the traversal. The live engine uses `hnswlib` and builds its
own multilayer graph from the inserted vectors.

```sh
uv run --frozen python - <<'PY'
from experiments.graph import Layer

layer = Layer()
layer.links = {0: {1, 2}, 1: {0}, 2: {0, 3}, 3: {2}}
distances = [1.0, 0.2, 0.3, 0.05]
for breadth in (1, 2):
    best = layer.search(0, lambda slot: distances[slot], breadth)
    distance, slot = best[0]
    print("breadth", breadth, "winner", slot, "distance", distance)
PY
```

```text
breadth 1 winner 1 distance 0.2
breadth 2 winner 3 distance 0.05
```

In the engine, `ef` controls search breadth. It is separate from the
requested result count `k`. Try [Compare searches](../playground.md#try-flavor-lab) on the larger recipe
dataset. Tiny datasets can make both settings look perfect.

## Measure the cost of a miss

If the exact top three IDs are `[3, 4, 0]` and another search returns
`[4, 3, 5]`, they share two IDs. **Recall@3** is `2 / 3`, about 67%.
This measure ignores ordering. In the experiment above, the first IVF
and PQ runs each have recall@1 of zero. Both wider runs reach 100% on
this one query.

For your own data, hold the vectors, metric, filters and `k` fixed. Set aside
queries that you did not use to tune the index. Compare each result with
an exact scan, then measure the time and memory each method needs.
Check whether ties at the last place explain a difference in IDs.

| Start with | When it makes sense | Measure before changing it |
| --- | --- | --- |
| Exact | Small eligible sets, strict results or a reference answer | Time per query as eligible rows grow |
| HNSW | Frequent queries with room for a graph in RAM | Recall and latency at different `ef` values |
| IVF-Flat | Nearby groups contain most of the useful rows | Lists probed and candidates scored |
| PQ | Scanning compact codes could reduce work on the originals | Recall, shortlist size, codebook cost and first-query time |

For the live engine, PQ adds a derived index alongside the original
vectors. A small code size alone cannot tell you the total storage cost.

[Previous · Tools and text vectors](04-tech-stack.md) · [Run a benchmark](../benchmarks.md) · [All docs](../README.md)
