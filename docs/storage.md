[Docs](README.md) / [Follow one insert](project-guide/02-flow.md)

# Storage and recovery in v2

Start with three questions when you inspect a data directory.

1. **What was written?** The vector files hold rows. The write-ahead log
   (WAL) records committed changes that recovery may need to finish.
2. **Which rows can a caller see?** Deletion markers exclude retired rows.
   A named collection also needs its SQLite mapping. The HTTP service needs
   the matching SQL database with its ownership records.
3. **How can a search run faster?** The graph and secondary indexes are
   derived from the live rows. The engine can rebuild them after verification.

## Inspect a disposable store

Watch two inserts and a deletion cross a checkpoint. This example opens a
new, temporary raw engine. It reads counters without modifying any existing
database. Run it from the repository root after [setup](README.md#set-up-once).

```sh
uv run --frozen python - <<'PY'
from pathlib import Path
from tempfile import TemporaryDirectory
from vec_db import VecDB

def report(db):
    s = db.stats()
    print("live", s["live"], "deleted", s["deleted"],
          "pending", s["pending_mutations"], "base", s["checkpoint_sequence"])

with TemporaryDirectory() as root:
    with VecDB(root, dim=2, capacity=8, space="l2") as db:
        db.add_batch([[2, 1], [6, 8]])
        db.delete(0)
        print("bytes", (Path(root) / "vectors.bin").stat().st_size)
        report(db)
        db.checkpoint()
        report(db)
    with VecDB(root, dim=2, capacity=8) as db:
        print(db.exact([6, 7], k=2))
PY
```

```text
bytes 136
live 1 deleted 1 pending 3 base 0
live 1 deleted 1 pending 0 base 3
[{'id': 1, 'distance': 1.0}]
```

The batch commits two numbered changes together. The deletion adds one.
The checkpoint moves the durable base to sequence 3. It leaves the deleted
slot in place. The file's **logical size** is 40 header bytes, 64 reserved
vector bytes (`8 × 2 × 4`) and 32 checksum bytes (`8 × 4`). The filesystem
can allocate a different number of bytes on disk.

## File inventory

For a raw store, look in the directory passed to `VecDB`. For a named
collection, start at `ROOT/collections/OWNER/NAME/`. Its `config.json`
and optional `current.json` sit above the active generation directory.
The rest of the engine files sit inside that generation.

Use one writer per data directory. Stop it before taking a
[paired backup](operations.md#offline-backup-and-restore). Restore into an
empty location and verify the dataset ID and owner mappings before cutover.

| File | Role |
| --- | --- |
| `vectors.bin` | Required first segment and exclusive lock. Each segment has a 40-byte little-endian header, capacity × dimension float32 elements and one CRC32 per slot. See the [header table](#header-anatomy). |
| `segments.json`, `part-*.bin` | Enabling growth creates the manifest even before a second segment exists. Keep it and every part it lists. The manifest records segment order and width. |
| `wal.json` | Required record of the dataset ID, metric, checkpoint digest, committed sequence, byte boundary and row count. A checksum protects these fields. |
| `redo-<base>.log` | Required when the committed byte boundary is nonzero. Only complete committed frames replay. |
| `deleted-<base>.json` | Required when the checkpoint base is nonzero. Preserve legacy deleted.json if present. |
| `embedding.json` | Required when bound to a provider. Model, dimensions and normalization must match. |
| `config.json`, `current.json` | A named collection requires its configuration. Before its first compaction the active directory defaults to `data/`. After compaction `current.json` selects the generation. |
| `records.db`, `registry.json` | Collection registry, typed public IDs, retired keys, allocation counter and JSON attributes. |
| Service SQL | Keep users, metadata, vector_dataset, insert_receipts and binary_vectors together with the matching vector files. |
| `hnsw.index`, `hnsw.json` | Rebuildable graph and manifest. A stale or invalid graph can be rebuilt on open. |
| `secondary-ivf-*.npz`, `secondary-pq-*.npz` | [Rebuildable snapshots](#secondary-index-files) for each metric, checked on demand. |

[Journal](../vec_db/storage/wal.py) appends and syncs redo frames before
publishing the committed prefix. The primary store then materializes rows.
Service SQL or the local registry decides which rows become visible.
Recovery validates checksums, replays the log and quarantines orphaned rows
before loading or constructing the graph. Never reconstruct missing metadata
by assuming the row count identifies a database.

[VecDB](../vec_db/storage/vec_db.py) checkpoints every 1,000 mutations by
default or on explicit request. It publishes the graph, persists tombstones
and rotates the WAL. Standalone close releases resources. The service also
checkpoints on normal shutdown. Larger graphs mark deleted labels in place
and rebuild at one quarter retired, at snapshot time if needed, or on an
incremental failure. Tiny graphs rebuild directly.

## Header Anatomy

The v2 format retains the original magic bytes so that existing stores can
reopen after the project rename.

| Offset | Size | Field | Type | Description |
| :--- | :--- | :--- | :--- | :--- |
| 0-7 | 8 B | magic | bytes | `b'COOLVEC\x00'` |
| 8-11 | 4 B | version | uint32 | `2` |
| 12-19 | 8 B | n_vecs | uint64 | Rows written in this segment, including retired slots |
| 20-27 | 8 B | dim | uint64 | Vector dimensionality (e.g., 3072) |
| 28-31 | 4 B | dtype | uint32 | `0` (float32) |
| 32-35 | 4 B | capacity | uint32 | Maximum vector capacity |
| 36-39 | 4 B | header CRC32 | uint32 | Checksum of bytes 0 through 35 |

## Vector Data Region

Within one segment the vectors start at offset 40 with no padding.
The byte offset for local row `i` is `40 + i * dim * 4`. In the example
above, slot 1 starts at byte 48. Its checksum starts at byte 108,
calculated as `40 + capacity * dim * 4 + i * 4`. A checksum is a short
value recomputed from the stored bytes to detect accidental changes.

For a growing store, first divide the global slot by the segment width.
The quotient gives the segment and the remainder gives the local row.
With a width of eight, slot 10 is row 2 in segment 1. Segment 0 is
`vectors.bin`. Follow `segments.json` for later files.

A table of little-endian CRC32 values follows the reserved vector region, one
per slot. Opening verifies file length, header and all published rows. Damage
to primary data stops startup. Restore a verified backup before continuing.
Version 1 has no checksum evidence. Keep the original files and SQL snapshot,
export live records with the matching old release offline, verify their IDs and
provenance, and import into a fresh version 2 directory. There is no automatic
in-place migration. Re-embedding from verified source text is safest when
the old count or embedding identity is uncertain.

## Storage writes

An append flushes the row before synchronizing its count. A failed synchronization
requires reopening the store before retrying. Back up existing files before
upgrading and inspect any disagreement between the index and the stored row count.

## Readers and writers

Two locks protect different boundaries.

- **Between processes**, the first open handle takes an exclusive file lock.
  Use one Linux worker per storage path on a local filesystem with advisory
  locking. Open the database after forking. A second writer fails fast.
- **Inside one handle**, a [read/write lock](../vec_db/storage/locks.py)
  lets searches and fetches overlap. Each read keeps a consistent view
  through ranking and ID translation. A waiting writer blocks new readers
  while existing reads finish. Changes, checkpoints and close run exclusively.

For example, if a search is translating slot 1 to `"lemonade"`, a concurrent
replacement must wait. Otherwise the query could score the old row and
try to look up its key after the mapping moved.

A candidate iterator must never mutate its database during a search.
Named collections serialize reads if the local SQLite build cannot share
a connection across threads. One reader at a time can build or refresh
a derived index. Searches can share the resulting immutable snapshot.

## Write-ahead recovery

See the [interrupted insert cases](project-guide/02-flow.md#what-if-a-write-stops-halfway)
for the difference between the log commit and the collection commit.

VecDB synchronizes checksummed, sequenced frames in a redo log before publishing
the committed byte offset in `wal.json`. In raw `VecDB`, that publication
commits the insert, deletion or copy-on-write replacement. A raw replacement
returns a new slot. A named collection commits its public ID mapping
separately in SQLite and keeps the original public ID.
Recovery reuses identical rows, appends missing rows and restores tombstones.
Only a tail beyond the committed offset may be discarded. Corrupt committed
frames or primary data require operator recovery. A failed write after publication
can take effect on reopen. Reopen after I/O failures before retrying.
An interrupt during a serialized mutation closes the handle. Reopen before reading or retrying a write.
The HTTP service still requires committed SQL metadata for visibility.
Back up the entire directory and SQL together with the writer stopped.
Only a newly created primary file can initialize a log. If wal.json is missing,
restore a complete backup. For a verified pre-log export, read live rows with
the original release and insert them into a fresh directory. Never initialize
a log over old rows because that could revive deletions.

Index snapshots are disposable. Before loading, the engine checks a manifest against the index digest, vector fingerprint, mutation sequence, excluded IDs and metric. A missing, damaged or stale snapshot is rebuilt from verified rows.

Snapshots are published after 1,000 mutations by default, on explicit
`db.checkpoint()`, and on graceful service shutdown. Set `checkpoint_every`
on VecDB to tune this. Closing the embedded engine alone leaves the log for
replay. Each checkpoint synchronizes the graph, manifest and deletion state
before atomically advancing the log generation. A crash between publications
can cause an index rebuild. Keep all files from the same generation together.

## Adopting older write-ahead logs

The WAL position binds a dataset UUID to the ordered file names, segment
positions, dimensions, capacity and verified row checksums at checkpoint.
Later rows are checked against the redo frames. The v2 row layout is unchanged.
An index rebuild cannot repair a primary mismatch. Restore a complete backup.

For a complete older log without a binding, stop writers, back up the entire
dataset and independently confirm file order, ownership, metric and contents.
Open the verified copy once with `VecDB(path, dim, space=space, identity=identity,
adopt_legacy=True)` using the original settings. For a named collection use
its active data generation. This records the supplied baseline and cannot
detect prior mix-ups. Never use the flag on an unverified restore or downgrade
a bound log to an older writer.

## Writer statistics

Call `store.stats()` on an embedded VecDB, `collection.engine.stats()` or
`app.state.vec_db.stats()` inside the trusted service process. No tenant
endpoint exposes these totals. Row and WAL counters are current under the
writer lock. Allocated filesystem blocks for the active directory are cached
for two seconds or until growth. Index bytes measure the last on-disk graph.
Checkpoint age measures time since the last durable rotation and is null
before the first. Rebuild time covers the last successful rebuild in this
process. Reads can wait for an active write or checkpoint.

The [original storage design](archive/storage.md) describes the prototype.

## Secondary index files

The first IVF-Flat or PQ search saves a disposable NumPy archive alongside
the vectors. Each method keeps one configuration per metric. On reopen the
first matching search checks the dataset ID, log sequence, row fingerprint,
settings and live labels before reuse. Missing, damaged or incompatible
archives cause a rebuild from the live vectors. A failed cache write does
not fail the search. Keep these files private like the vectors themselves.

## Index cache budget

`VecDB(..., index_cache_bytes=64 * 1024**2)` keeps up to 64 MiB of secondary
index payload per handle by default. The same option works on `Catalog.create`.
Set `VEC_DB_INDEX_CACHE_BYTES` for the service. Zero disables retention while
keeping disk snapshots. The least recently used compatible model is evicted
first. A model larger than the budget can serve a query without evicting other
models. A small budget can increase the cost of repeated queries and writes.

Inspect `db.stats()["index_cache"]` for the budget, retained bytes, entry
count, hits, misses and evictions. Hits include reuse for an incremental
update. The byte count includes array payloads and an estimate for visibility
sets. Allow additional memory for Python objects, HNSW, mapped vectors, work
during builds, active queries and any PQ snapshots the application retains.
