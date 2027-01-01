[Docs](README.md) / [Worked examples](project-guide/05-decisions.md)

# Search and scoring

A **metric** decides how close two vectors are. A **strategy** decides
which candidates to inspect. Start with an exact scan and choose a metric
that agrees with your idea of a good match. Try faster methods on the
same data and measure [recall](benchmarks.md#read-a-report).

| Goal | Python | HTTP `POST /vec/query` | Important constraint |
| --- | --- | --- | --- |
| Score all eligible rows | `db.exact(q)` or `notes.query(q, where=...)` | `"strategy":"exact"`, the default | Use for any supported dense metric. |
| Follow a graph | `db.search(q)` | `"strategy":"hnsw"` | The metric must match the graph to use it. |
| Check nearby groups | `db.ivf_search(q)` | `"strategy":"ivf_flat"` | Cosine or unweighted Euclidean only. |
| Scan compact codes and rescore | `db.pq_search(q)` | `"strategy":"pq"` | Cosine or unweighted Euclidean only. |
| Compare flags | `BinaryDB.search` | `POST /vec/binary/query` | A separate exact search over equal-width bit strings. |

## Which IDs enter the search?

Use `db.exact(q, k=10)` as a reference for approximate search. The embedded
`VecDB` also supports `eligible` for physical row numbers and `exclude` for a
single row. Exact results sort by increasing distance and then physical row
number. The collection translates winning slots back to public IDs after
ranking. A tie between two drinks therefore need not be alphabetical. The
default scan block holds 512 rows.

Named collections use **public record IDs**. For example,
`notes.ivf_search(q, eligible=["a", "b"])` and
`notes.pq_search(q, eligible=["a", "b"])` follow the current live records
even after replacement or compaction. The string `"1"` and integer `1` refer
to different records. Passing `eligible=[]` returns no results.
For metadata predicates use `notes.query(q, where={"iced": True})`. That
method uses an exact scan. `notes.search(q)` has no `where` argument.

## Metrics

The engine returns a `distance`. Lower values win, even when the numbers
are negative. These examples compare tea `[2, 1]` with the request `[6, 7]`.
The last two use the bit strings `1001` and `1101`.

| Metric | Calculation | Result | Use when |
| --- | --- | ---: | --- |
| Euclidean (L2) | √(4² + 6²) | 7.2111 | Absolute changes in comparable units matter. |
| Manhattan (L1) | 4 + 6 | 10 | You want to add individual gaps directly. |
| Weighted Euclidean | √(1 × 4² + 4 × 6²) | 12.6491 | Acidity should count four times as much in the squared sum. |
| Cosine | 1 − 19 / (√5 × √85) | 0.0784 | Proportions or direction matter most. |
| Dot product | −(2 × 6 + 1 × 7) | −19 | Larger values aligned with the query should score better. |
| Hamming | One position differs | 1 | Every different bit costs one. |
| Jaccard | One difference across three active positions | 0.3333 | Shared zeros should carry no weight. |

The **dot product** multiplies corresponding numbers and adds the products.
A vector's **length** is the square root of its dot product with itself.
Cosine similarity divides the dot product by the product of the two
lengths. A zero vector has no direction. If your inputs are already unit
length, squared Euclidean distance equals twice the cosine distance.
Both then give the same mathematical ranking.

Try the dense calculations without creating any files.

```sh
uv run --frozen python - <<'PY'
from vec_db import DistanceMetric, get_distance

for metric in DistanceMetric:
    weights = [1, 4] if metric == DistanceMetric.WEIGHTED_EUCLIDEAN else None
    score = get_distance([2, 1], [6, 7], metric, weights=weights)
    print(metric.value, round(score, 4))
PY
```

```text
euclidean 7.2111
dot_product -19.0
cosine 0.0784
manhattan 10.0
weighted_euclidean 12.6491
```

### Stored space and query overrides

A store's `space` sets the default metric and the graph's geometry.
`"cosine"` maps to `DistanceMetric.COSINE`, `"l2"` to `EUCLIDEAN` and
`"ip"` to `DOT_PRODUCT`. A fresh dense store defaults to cosine.
Use finite float32 inputs with the configured dimension. Cosine requires
nonzero vectors. Check the scale of each feature before adding rows. A
price in cents can overwhelm an unweighted rating between zero and ten.

Choose a scoring rule per request with `"metric": "euclidean"` in the
`/vec/query` JSON body, or `?metric=euclidean` on `/vec/similarity` and
`/vec/distance`. Options are `cosine`, `euclidean`, `dot_product` (negative dot),
`manhattan` and `weighted_euclidean`. Omitting the option preserves the current default. A request
override leaves the user preference and graph space unchanged. IVF-Flat
and PQ can build a separate index for another supported metric.
Embedded `search`, `exact` and collection `query` accept a `DistanceMetric`
using the `metric` keyword. In Flavor Lab, **Compare scores** shows the
winners side by side for the same preferences.

For weighted Euclidean distance, use `metric=DistanceMetric.WEIGHTED_EUCLIDEAN`
and `weights=[1, 0, 4]` on a three-dimensional query. The distance is the square
root of the sum of weighted squared differences. A zero weight ignores that
dimension. Weights must be finite, nonnegative and match the dimension, with
at least one positive value. Omitted weights mean equal importance. Weighted
queries always scan eligible rows. The original Euclidean option also accepts
weights. Send `"metric":"weighted_euclidean"` with a `weights` array to
`/vec/query`, or repeat `weights` in the similarity or distance URL.
In Flavor Lab choose **Weighted Euclidean** to adjust each flavor's importance.

Use `db.exact(query, metric=DistanceMetric.MANHATTAN)` for the sum of absolute
differences (L1). It also works with `get_distance` and `filtered_search`.
L1 is a query-time option. Use an L2 store if you need to insert zero vectors.
HNSW cannot score Manhattan, so filtered L1 searches always scan eligible rows.

## HNSW

HNSW stands for Hierarchical Navigable Small World. Its graph links nearby
vectors at several levels. Sparse upper levels help the search move across
the dataset. Lower levels explore local neighbors. The engine's graph
defaults are `m=32` for connectivity, `ef_construction=200` for the breadth
of the build search and `ef=50` for the breadth of a query. Benchmark
profiles can override these numbers.

Embedded `db.search(q, k=10)` uses the graph when the requested metric matches
its space. The graph selects up to ten candidates in this example. The engine
rechecks inner products, ties and scores near numerical limits using the stored
vectors. Other graph scores retain native float32 precision. Candidate selection
is approximate in both cases.

The [HTTP API](api-demo.md) defaults to an exact scan over the caller's
eligible records. Set `"strategy":"hnsw"` or `"approximate":true` on
`POST /vec/query`. The similarity endpoint accepts `?approximate=true`.
The filtered graph search collects eligible IDs in memory and reranks its
candidates exactly. The filtered path tries the graph when
there are at least `max(128, 2*k)` eligible rows and the metric matches.
It requests `2*k` candidates. Small sets, incompatible metrics or too few
eligible candidates fall back to an exact scan of the allowed rows.

### Tune HNSW recall

Run `db.tune_hnsw(validation_queries, k=10, target=0.95)` on a representative
sample during a quiet period. It holds the exclusive lock, computes exact
neighbors once and tries increasing search breadths (`ef`). It returns the
measured recall by breadth and keeps the smallest tested value that meets
the target. If none succeeds, the previous value stays in effect. Pass
`efforts=[80, 400, 1600, 3200]` to choose the candidates.

Use different queries for the final benchmark. A higher breadth costs more
query time. To reuse the selection on reopen, pass the chosen `ef` in
`index_settings` with the same `m` and `ef_construction`. Changing only
`ef` reuses the stored graph. The million-vector benchmark keeps its original
settings by default. Its `--profile recall` uses a fixed breadth of 3,200
without tuning on the measured queries.

## IVF-Flat

The [six-row example](project-guide/05-decisions.md#ivf-flat-can-look-in-the-wrong-group)
shows how an inverted file (IVF) can skip the best neighbor. `nlist` requests
a number of groups. `nprobe` tells the search how many groups to try first.
“Flat” means the search scores original vectors inside those groups.

Use `db.ivf_search(query, k=5, nlist=16, nprobe=2)` on a VecDB or named
collection. The first call trains deterministic k-means on a bounded sample
and assigns live rows to inverted lists. Queries check the closest lists,
widening for sparse filters until they can return k rows or run out. Original
vectors supply exact scores within those lists. Probe all lists for an exact
result. Duplicate samples or small stores can yield fewer than `nlist` lists.
Pass a dictionary as `profile` to see list and candidate counts.
The engine gathers labels from the selected lists in arrays. It scores
up to 4,096 vectors per block, with smaller blocks for high dimensions.
Distance ties at the cutoff favor the lowest row numbers. This batching
keeps the probe policy and the set of candidates unchanged.

Use `nprobe="auto"` to adjust the number of lists for each query. The ratio
of the nearest to median squared centroid distance scales the probe count
up to half the lists (rounded up), with a minimum of two when available.
Queries close to a centroid use fewer probes. Sparse filters can still widen
the search to fill the requested result count. The HTTP API accepts
`"nprobe":"auto"` too. The benchmark's recall profile uses this option.

Send `"strategy":"ivf_flat","nprobe":2` to `POST /vec/query` with a vector or
text. The service requests 16 lists. Choose cosine or unweighted Euclidean.
Lists cover the live store. Ownership and filters apply before ranking.
Building runs under the store lock. Matching [snapshots](storage.md#secondary-index-files)
survive a restart. Use exact search
for write-heavy workloads. Existing `approximate` requests still use HNSW.

## Product quantization

In [the same six-row example](project-guide/05-decisions.md#product-quantization-can-give-different-rows-the-same-code),
two different rows receive the same approximate score. `parts` sets the
number of pieces per vector, `levels` limits the representative values for
each piece and `rerank` sets how many original rows to revisit per result.

For example, split a 32-dimensional vector into eight parts of four
values each. Its original float32 numbers occupy 128 bytes. Its eight
codes occupy eight bytes. The shared codebooks, row IDs and original
vectors are additional storage. For a Euclidean query the engine computes
a table of squared distances to the centers for each part. It looks up
one entry per part, adds the eight values and takes the square root.
This estimates the distance before exact reranking.

Use `db.pq_search(query, k=5, levels=16, rerank=4)` for Euclidean
or cosine retrieval. Each subvector gets a one-byte code pointing to its
nearest learned center. Parts may have unequal sizes. The search sums
per-part lookup tables and reranks up to `k * rerank` eligible candidates
with the original vectors. This preserves distance units and cutoffs, but
the shortlist can miss neighbors. Named collections support the same call.
For `POST /vec/query` choose `"strategy":"pq"` and optionally `"rerank":4`.
Default training uses up to eight parts and sixteen centers per part.
Search reuses a lookup buffer while scanning each block. It selects the
shortlist by estimated distance and row ID, then sorts that shortlist once.
The reranking limit and the number of bytes per code stay the same.

On embedded stores or named collections, pass `levels=256, refine=True`
to `pq_search` to use the full range of each byte. Each subspace compares
the standard codebook with a seeded k-means++ restart and keeps the lower
training error. The code width stays the same. Larger codebooks cost extra
memory and take longer to build. Measure recall on held-out queries before
choosing settings. The benchmark's recall profile uses this configuration
with the same eightfold shortlist as the baseline.

For a compact read-only snapshot, use `index = db.pq_snapshot()` on a
nonempty VecDB. An empty store returns `None`. After closing the store,
`index.search(query)` works from codes and codebooks alone and returns
estimated distances. The snapshot retains the rows visible when built,
including any later deleted rows. Keep it private and discard it on changes.
Live `pq_search` refreshes the snapshot as needed. `index.stats()` reports
array bytes including separate ID storage. PQ adds a derived index
alongside the original files and graph. Small datasets can cost more than
raw floats once codebooks are included.

## Binary vectors

In Flavor Lab, choose Hamming or Jaccard. A rating of five or more
turns a flavor on. Move a slider through five to see which bits change.

Use a separate directory for packed bits. Hamming counts positions that
differ. Jaccard distance divides that count by the number of positions
where either vector has a 1. Two all-zero vectors have distance zero.

```sh
uv run --frozen python - <<'PY'
from tempfile import TemporaryDirectory
from vec_db import BinaryDB, BinaryMetric

with TemporaryDirectory() as root:
    with BinaryDB(root, dim=4) as flags:
        key = flags.add([1, 0, 0, 1])
        print(flags.search([1, 1, 0, 1], metric=BinaryMetric.JACCARD))
        print(flags.get(key))
PY
```

```text
[{'id': 0, 'distance': 0.3333333333333333}]
[1, 0, 0, 1]
```

The embedded SQLite file `binary.db` stores packed bytes and the bit width.
Close it before copying it for backup. This separate store does not use
the dense collection backup command. IDs are stable across deletes.
Use `add_batch` for atomic groups or `delete(key)` to remove a row.

The authenticated service accepts `POST /vec/binary` with
`{"vector":[1,0,0,1]}`. Use its ID for `GET` or `DELETE /vec/binary/{id}`.
Search with `POST /vec/binary/query` and
`{"vector":[1,1,0,1],"metric":"jaccard","k":5}`. The default is `hamming`.
Each exact scan considers only the caller's vectors of the same length.
Use 1 to 65,536 integer bits. No embedding provider is called.

Startup creates the additional `binary_vectors` SQL table and its owner and
width index through the existing schema initializer. Existing dense rows
are unchanged. Before upgrading, back up the paired service. Verify a binary
write, read and search after startup. Use the updated service backup tool
to preserve these rows. If rolling back the app, leave the table intact
and keep the newer backup tool. Older versions do not export binary rows.

## Incremental updates

A warm index applies changes on its next query. IVF assigns newly visible
rows to the existing centroids. PQ encodes only those rows with the existing
codebooks. Both drop deleted and hidden IDs. An earlier detached PQ snapshot
stays unchanged. Checkpoint and close save refreshed indexes. A cold search
with a stale disk snapshot rebuilds from live data.

If the collection grows substantially or its distribution changes, compare
recall with an exact scan and call `db.retrain_indexes()` to refit the
resident models. A one-row training set yields only one centroid per space
until a refit. Changing index settings can also trigger fresh training.
