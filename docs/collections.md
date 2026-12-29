# Embedded collections

From the checkout with Python 3.12+, NumPy 2 and hnswlib 0.8.0 installed,
run this with no web server, SQL configuration or provider credentials.
The example uses the ignored `data/example` directory. Use separate private
storage outside the checkout for durable records. `make clean` removes `data/`.

```python
from vec_db import VecDB

with VecDB("data/example", dim=2, capacity=8) as store:
    store.add([0, 1])
with VecDB("data/example", dim=2, capacity=8) as store:
    print(store.search([0, 1]))
```

The context manager releases the writer lock on exit. Use a separate directory
for FastAPI. The service loads SQL and embedding integrations on demand.

Use `Catalog(root, owner="alice")` for named embedded collections. The trusted
caller supplies the authenticated owner. Each owner has separate directories,
IDs and indexes. Only use trusted storage roots. Call `catalog.create("notes",
dim=384, space="cosine", capacity=5000, index_settings={"ef": 80})` or
`catalog.open("notes")` in a context manager. Use `catalog.names()` to list them.
Options include an embedding identity dictionary with a matching dimension.
Existing single-store directories still open directly with VecDB.

Named collections use a local SQLite registry alongside the vector store.
`notes.add(vector, record_id="doc-1", metadata={"topic": "tea"})` returns a
collection-scoped ID. Omit the ID for an integer starting at zero. Strings
and integers are distinct. Duplicate IDs, including deleted IDs, are rejected.
After a timeout look up the supplied ID before retrying. Use `replace` to
change the vector without changing its ID. Legacy collection slots initially
keep their numeric IDs. Back up the whole directory including records.db.
The HTTP service and standalone VecDB retain their existing numeric API.

## Reading collection records

Use `page = notes.list_records(limit=50)`, then pass `after=page["next"]`
until next is None. Zero is a valid cursor. Pages follow lexical order of
JSON-encoded IDs, so strings and integers stay distinct. The cursor is
exclusive and survives compaction and deletion. Each page sees current
records. New keys before the cursor are skipped. Use
`notes.get_batch([0, "0", 0])` for ordered results with repeats and None
for missing or deleted keys. Both calls allow 1–128 records. IDs always
return. The default fields include metadata. Pass `fields=()` for IDs alone
or `fields=("vector", "metadata")` to include copied NumPy vectors.

## Filter by metadata

Collection metadata and filters accept JSON objects with string keys at every
level and finite numbers. Filters require every selected top-level key to exist.
Null matches only null. Booleans differ from numbers, while 0 and 0.0 compare
equal. Nested objects match exactly regardless of key order. Array order matters.

Use `notes.query(vector, where={"tag": "tea"}, max_distance=0.5)` to search
eligible records and keep scores at or below the cutoff. See the
[search guide](search.md) for scoring rules and index options.

## Batch writes

Use `db.add_batch(vectors)`, or `notes.add_batch([{"record_id": "a", "vector": [1, 0]}])`
for a named collection. Authenticated `POST /vec/batch` accepts
`{"items":[{"text":"red"},{"text":"blue"}]}` and assigns fresh numeric IDs.
All paths return IDs in input order. A group fits 1–128 rows and 16 MiB of
float32 data. Invalid vectors or duplicate collection keys reject the group.
One redo commit covers the whole group. After a post-commit error reopen to
resolve the outcome. Service metadata and collection mappings commit separately
as a group. Unmapped slots are quarantined. Retrying without supplied keys
can duplicate a successful group.

Set `grow=True` on VecDB or catalog creation to interpret capacity as the
row count per segment. A v2 file remains segment zero. Additional fixed-size
files are preallocated on Linux before the versioned manifest and log commit.
Choose a segment size that fits the available disk. Reopen automatically
detects segmented stores. The graph grows in memory. Back up the manifest,
all segments and recovery files together. Fixed capacity remains the default.

## Reclaim deleted slots

Close the named collection and call `catalog.compact("notes")`. This requires
temporary space for a second generation. It copies live rows in bounded groups,
rebuilds the index and mapping, checks the new generation, publishes its pointer
and retires the old files. Public IDs, reserved keys, ownership and live metadata
survive the move. The return value reports allocated bytes before and after.
An interruption around publication can leave an unused generation on disk.
Keep the collection directory private. Do not run this on service storage
or on a raw VecDB directory.

## Metadata indexes

For frequent equality filters on a top-level field, call
`notes.create_metadata_index("tag")` once. SQLite builds a partial expression
index over live records and updates it in the same transaction as each write.
`notes.query(q, where={"tag": "tea"})` then narrows the candidates before
decoding metadata. The normal JSON comparison still checks every predicate.
Nested objects, arrays and values SQLite cannot compare reliably use the scan
path. Fields are case sensitive. Use an ASCII letter or underscore first,
then letters, digits or underscores, up to 64 characters.

Use `notes.metadata_indexes()` to inspect the registry and
`notes.drop_metadata_index("tag")` to remove the index. Creation holds the
collection lock while SQLite backfills existing records. Schedule this on a
collection during a quiet period with disk space for the extra index. Existing
collections require no migration unless you opt in. Use SQLite with JSON
support on all writers, including during a rollback, or drop the index first.
