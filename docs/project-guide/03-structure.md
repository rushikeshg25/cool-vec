[Docs](../README.md) / [Project guide](README.md)

# 3. Read the code one question at a time

Start in [records.py](../../vec_db/records.py) at `Collection.query`.
You can understand an entire exact search before reading any of the graph
code. Open [test_records.py](../../tests/test_records.py) alongside it.

## Trace the iced filter

1. In `test_predicates`, find the record that matches the query vector
   perfectly. Its tag is tea. The query asks for milk. Why does milk win?
2. In `Collection.query`, find the local function `eligible`. It asks
   [attributes.select_candidates](../../vec_db/attributes.py) for possible
   rows. It decodes their JSON and checks each requested key with `equal`.
   Follow `yield slot`. Python provides one matching slot at a time as
   the search consumes the iterator.
3. In [VecDB.exact](../../vec_db/storage/vec_db.py), follow `candidates`.
   The engine skips deleted, quarantined and explicitly excluded slots.
4. In [exact.top_k](../../vec_db/storage/exact.py), find `get_batch` and
   `scores`. Each row gets one distance. The sort key is the distance
   followed by the slot. Check which entries survive `[:k]`.
5. Back in `Collection.query`, find `max_distance` and `_results`. The
   cutoff can shorten the list. The last SQL lookup translates slots into
   public IDs while keeping the ranked order.

Run the filter test, a public ID test and a simulated interrupted write.
The final test makes a temporary store report a disk error after log
publication. It reopens twice and checks that the single row appears once.

```sh
uv run --frozen python -m pytest -q \
  tests/test_records.py::test_predicates \
  tests/test_records.py::test_logical_ids \
  tests/test_wal.py::test_replay
```

Expect three passing tests. The `::` selects one test function in a file.
To follow the failure, read [test_replay](../../tests/test_wal.py), then
`Journal.recover` in [wal.py](../../vec_db/storage/wal.py).

## Find a component

Each row pairs the implementation with an example of the behavior it protects.

| Question | Implementation | Tests |
| --- | --- | --- |
| Which names can an owner open? | [catalog.py](../../vec_db/catalog.py) | [Collections](../../tests/test_collections.py) |
| How do IDs and filters survive writes? | [records.py](../../vec_db/records.py), [attributes.py](../../vec_db/attributes.py) | [Records](../../tests/test_records.py), [indexes](../../tests/test_attributes.py) |
| What keeps a batch together? | [vec_db.py](../../vec_db/storage/vec_db.py), [wal.py](../../vec_db/storage/wal.py) | [Batches](../../tests/test_batch.py), [durability](../../tests/test_durability.py) |
| How does a slot become a file offset? | [segments.py](../../vec_db/storage/segments.py), [vec_store.py](../../vec_db/storage/vec_store.py) | [Growth](../../tests/test_segments.py), [integrity](../../tests/test_integrity.py) |
| Can a write interrupt a read? | [locks.py](../../vec_db/storage/locks.py), [reading and serialized](../../vec_db/storage/vec_store.py) | [Readers](../../tests/test_readers.py), [writer lock](../../tests/test_lock.py) |
| What can be rebuilt after a restart? | [vec_db.py](../../vec_db/storage/vec_db.py), [secondary.py](../../vec_db/storage/secondary.py) | [Graph recovery](../../tests/test_recovery.py), [secondary indexes](../../tests/test_secondary.py) |
| How are live records copied? | [compaction.py](../../vec_db/compaction.py), [backup.py](../../vec_db/backup.py) | [Compaction](../../tests/test_compaction.py), [restore](../../tests/test_backup.py) |

## Find a search algorithm

| Question | Implementation | Tests |
| --- | --- | --- |
| How do two vectors get one score? | [distance.py](../../vec_db/distance.py), [types.py](../../vec_db/types.py) | [Distances](../../tests/test_distance.py), [weights](../../tests/test_weighted.py) |
| Which neighbors form the reference answer? | [exact.py](../../vec_db/storage/exact.py) | [Exact scans](../../tests/test_exact.py) |
| Who follows graph links? | [hnsw_index.py](../../vec_db/storage/hnsw_index.py) wraps the native library. [experiments/graph.py](../../experiments/graph.py) provides a separate Python implementation to study. | [Tuning](../../tests/test_hnsw_tuning.py), [Python graph](../../tests/test_python_graph.py) |
| How do clusters become lists? | [clusters.py](../../vec_db/storage/clusters.py), [ivf.py](../../vec_db/storage/ivf.py) | [IVF-Flat](../../tests/test_ivf.py) |
| Which codes make the shortlist? | [pq.py](../../vec_db/storage/pq.py), [ranking.py](../../vec_db/storage/ranking.py) | [Product quantization](../../tests/test_pq.py) |
| How does bit search differ? | [binary.py](../../vec_db/binary.py), [binary routes](../../api/routers/binary.py) | [Binary search](../../tests/test_binary.py) |

## Follow a request outside the engine

- **HTTP.** [main.py](../../main.py) sets up the app.
  [service_store.py](../../api/service_store.py) verifies the dataset.
  [User routes](../../api/routers/user.py) issue tokens and
  [auth.py](../../api/auth.py) resolves the caller. Follow `insert` and
  `query_vectors` in [vec.py](../../api/routers/vec.py). Compare the
  [SQL tables](../../vec_db/models.py) with the [HTTP test](../../tests/test_api_example.py).
- **Demos.** [playground/app.py](../../playground/app.py) routes requests.
  Read [flavors.py](../../playground/flavors.py) for recipe comparisons or
  [search.py](../../playground/search.py) for the temporary text index.
  Check [Flavor Lab](../../tests/test_flavors.py) and [Orbit](../../tests/test_orbit.py).
- **Performance.** [benchmark.py](../../benchmark.py) times the engine.
  Follow `measure` in [million.py](../../experiments/million.py) to see which
  work the timer excludes. [test_million.py](../../tests/test_million.py)
  checks the report on smaller data.

For the full suite, run `make test`. PostgreSQL tests require a dedicated
test database in `COOL_VEC_TEST_POSTGRES`. Leave it unset to skip those cases.

[Previous · Record lifecycle](02-flow.md) · [Next · Tools and text vectors](04-tech-stack.md)
