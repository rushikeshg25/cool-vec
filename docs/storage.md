# Storage and recovery in v2

Use one writer per data directory. Stop it before taking a
[paired backup](operations.md#offline-backup-and-restore). Restore into an
empty location and verify the dataset ID and owner mappings before cutover.

| File | Role |
| --- | --- |
| `vectors.bin` | Required first segment and exclusive lock. Each segment has a 40-byte little-endian header, capacity × dimension float32 elements and one CRC32 per slot. See the [header table](#header-anatomy). |
| `segments.json`, `part-*.bin` | Required after growth. The manifest gives segment order and width. Physical slots never shift on deletion. |
| `wal.json` | Required checksummed recovery position with dataset ID, metric, checkpoint digest, committed sequence, byte boundary and row count. |
| `redo-<base>.log` | Required when the committed byte boundary is nonzero. Only complete committed frames replay. |
| `deleted-<base>.json` | Required when the checkpoint base is nonzero. Preserve legacy deleted.json if present. |
| `embedding.json` | Required when bound to a provider. Model, dimensions and normalization must match. |
| `config.json`, `current.json` | A named collection requires its configuration and active generation. Before its first compaction, the default generation is data. |
| `records.db`, `registry.json` | Collection registry, typed public IDs, retired keys, allocation counter and JSON attributes. |
| Service SQL | Keep users, metadata, vector_dataset, insert_receipts and binary_vectors together with the matching vector files. |
| `hnsw.index`, `hnsw.json` | Rebuildable graph and manifest. An invalid cache is discarded on open. |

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
| 12-19 | 8 B | n_vecs | uint64 | Current vector count |
| 20-27 | 8 B | dim | uint64 | Vector dimensionality (e.g., 3072) |
| 28-31 | 4 B | dtype | uint32 | `0` (float32) |
| 32-35 | 4 B | capacity | uint32 | Maximum vector capacity |
| 36-39 | 4 B | header CRC32 | uint32 | Checksum of bytes 0 through 35 |

## Vector Data Region

Starting at offset 40, vectors are stored contiguously without padding. The byte offset for vector `i` is `40 + i * dim * 4`.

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

Use one Linux worker per storage path on a local filesystem with advisory locking. Open the database after forking. A second writer fails fast. Searches and fetches on the same handle can overlap. A read holds its view
through ranking and ID translation. A waiting writer blocks new readers while
active readers finish. Changes, checkpoints and close are exclusive. A candidate
iterator must not mutate its database during a search. Named collections
serialize reads if the local SQLite build cannot share a connection across
threads. One reader at a time can build or refresh a derived index. Searches
can share the resulting immutable snapshot.

## Write-ahead recovery

VecDB synchronizes checksummed, sequenced frames in a redo log before publishing
the committed byte offset in wal.json. That publication commits an embedded
insert, deletion or copy-on-write replacement (which returns a new slot).
Recovery reuses identical rows, appends missing rows and restores tombstones.
Only a tail beyond the committed offset may be discarded. Corrupt committed
frames or primary data require operator recovery. A failed write after publication
can take effect on reopen. Reopen after I/O failures before retrying.
A caught interrupt closes the handle. Reopen before reading or retrying a write.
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
