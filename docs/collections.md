[Docs](README.md) / [First search](project-guide/00-first-search.md)

# Embedded collections

Use a **named collection** when your application needs stable keys such as
`"tea"`, filterable attributes or pages of records. Use **VecDB** directly
when physical row numbers are enough. Both run in your Python process.

## Choose an operation

| Goal | Named collection | Raw engine |
| --- | --- | --- |
| Fetch a known record | `notes.get("a")` | `db.get(0)` |
| Find the nearest eligible records | `notes.query(q, where={"tag": "tea"})` | `db.exact(q, eligible=[0, 2])` |
| Replace a vector | `notes.replace("a", v)` keeps the public key and metadata | `db.replace(0, v)` returns a new slot |
| Remove a record | `notes.delete("a")` reserves the key | `db.delete(0)` retires the slot |
| Inspect space | `notes.engine.capacity_info()` | `db.capacity_info()` |

### Try the raw engine

After [setup](README.md#set-up-once), run this example from the checkout.
The directory exists until the outer block exits. The second handle reads
the stored vector after the first has closed.

```sh
uv run --frozen python - <<'PY'
from tempfile import TemporaryDirectory
from vec_db import VecDB

with TemporaryDirectory() as root:
    with VecDB(root, dim=2, capacity=8, space="l2") as db:
        print(db.add([2, 1]))
    with VecDB(root, dim=2, capacity=8) as db:
        print(db.exact([2, 2], k=1))
PY
```

```text
0
[{'id': 0, 'distance': 1.0}]
```

The context manager releases the writer lock on exit. To keep records,
choose a private directory outside the checkout. `make clean` removes
`data/`. Keep the HTTP service in a separate directory.

## Named collections

Owners and collection names accept 1 to 80 ASCII letters, digits, underscores
or hyphens. For a fresh collection, the default capacity is 10,000 slots and
the default space is cosine. Choose `space="l2"` for Euclidean or `"ip"` for
inner product. Use `create` once and `open` on later runs. The saved configuration
determines the dimension and space on reopen.

Use `Catalog(root, owner="alice")` for named embedded collections. The trusted
caller supplies the authenticated owner. Each owner has separate directories,
IDs and indexes. Only use trusted storage roots. Call `catalog.create("notes",
dim=384, space="cosine", capacity=5000, index_settings={"ef": 80})` or
`catalog.open("notes")` in a context manager. Use `catalog.names()` to list them.
Options include an embedding identity dictionary with a matching dimension.
Existing single-store directories still open directly with VecDB.

Named collections use a local SQLite registry alongside the vector store.
`notes.add(vector, record_id="doc-1", metadata={"topic": "tea"})` returns a
collection-scoped ID. A supplied key can be a string
of 1 to 256 characters or an integer from 0 through 2⁶³ − 1. Omit the ID
to allocate an integer, starting at zero and skipping reserved keys. Strings
and integers are distinct. Duplicate IDs, including deleted IDs, are rejected.
After a timeout look up the supplied ID before retrying. Use `replace` to
change the vector without changing its ID. Legacy collection slots initially
keep their numeric IDs. Back up the [whole collection](operations.md#offline-backup-and-restore), including `records.db`.
The HTTP service and standalone VecDB retain their existing numeric API.

## Reading collection records

Pagination walks the keys in order. A batch read takes keys you already
know. Try both on the same collection.

```sh
uv run --frozen python - <<'PY'
from tempfile import TemporaryDirectory
from vec_db import Catalog

with TemporaryDirectory() as root:
    catalog = Catalog(root, owner="demo")
    with catalog.create("notes", dim=2, capacity=8) as notes:
        notes.add([2, 1], record_id=0, metadata={"tag": "tea"})
        notes.add([6, 8], record_id="0", metadata={"tag": "lemonade"})
        notes.add([6, 7], record_id=1, metadata={"tag": "cider"})
        notes.create_metadata_index("tag")
        print(notes.query([2, 1], where={"tag": "tea"}))
        cursor = None
        while True:
            page = notes.list_records(limit=1, after=cursor, fields=())
            print(page["items"])
            cursor = page["next"]
            if cursor is None:
                break
        print(notes.get_batch([0, "missing", "0", 0], fields=()))
PY
```

```text
[{'id': 0, 'distance': 0.0}]
[{'id': '0'}]
[{'id': 0}]
[{'id': 1}]
[{'id': 0}, None, {'id': '0'}, {'id': 0}]
```

The second page returns the cursor `0`. Testing `if not cursor` would
skip the third record. Only `None` means the end.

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

## Capacity and growth

Set `grow=True` on VecDB or catalog creation to interpret capacity as the
row count per segment. A v2 file remains segment zero. Additional fixed-size
files are preallocated on Linux before the versioned manifest and log commit.
Choose a segment size that fits the available disk. Reopen automatically
detects segmented stores. The graph grows in memory. Back up the manifest,
all segments and recovery files together. Fixed capacity remains the default.

## Reclaim deleted slots

[Watch a replacement and compaction](project-guide/02-flow.md#watch-records-move) to see how the counters change.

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
