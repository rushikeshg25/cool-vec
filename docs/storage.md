# Storage and recovery in v2

Use one writer per data directory. Stop it before taking a
[paired backup](../README.md#offline-backup-and-restore). Restore into an
empty location and verify the dataset ID and owner mappings before cutover.

| File | Role |
| --- | --- |
| `vectors.bin` | Required first segment and exclusive lock. Each segment has a 40-byte little-endian header, capacity × dimension float32 elements and one CRC32 per slot. See the [header table](../README.md#header-anatomy). |
| `segments.json`, `part-*.bin` | Required after growth. The manifest gives segment order and width. Physical slots never shift on deletion. |
| `wal.json` | Required checksummed recovery position with dataset ID, metric, checkpoint digest, committed sequence, byte boundary and row count. |
| `redo-<base>.log` | Required when the committed byte boundary is nonzero. Only complete committed frames replay. |
| `deleted-<base>.json` | Required when the checkpoint base is nonzero. Preserve legacy deleted.json if present. |
| `embedding.json` | Required when bound to a provider. Model, dimensions and normalization must match. |
| `config.json`, `current.json` | A named collection requires its configuration and active generation. Before its first compaction, the default generation is data. |
| `records.db`, `registry.json` | Collection registry, typed public IDs, retired keys, allocation counter and JSON attributes. |
| Service SQL | Keep users, metadata, vector_dataset and insert_receipts together with the matching vector files. |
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

The [old plan](archive/storage.md) describes the original prototype.
