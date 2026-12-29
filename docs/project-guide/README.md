# Slate Vec DB project tour

Start with [Flavor Lab](../playground.md#try-flavor-lab) for a visual search or
[run the HTTP example](../api-demo.md) for the authenticated path.

1. [main.py](../../main.py) selects the 3072-dimensional Gemini or demo
   provider on import. The FastAPI lifespan opens the SQL-paired store and
   checkpoints on a clean shutdown. The demo fixture is deterministic random
   data. [Flavor Lab](../../playground/flavors.py) uses four visible ratings
   and the embedded database. [Orbit](../playground.md#try-orbit) uses a
   separate word-weighting encoder in a disposable index.
2. [Service startup](../../api/service_store.py) checks dataset identity and
   [reconciles SQL](../../api/routers/vec.py) before graph restoration.
   Readiness checks SQL binding and local writer availability.
3. [HTTP operations](../../api/routers/vec.py) use authenticated numeric
   slots. Embedding runs outside the SQL transaction. A write commits its
   text, owner and optional receipt together. Searches filter by owner before
   ranking. Exact is the default. An approximate query can request filtered
   HNSW candidates followed by exact scoring. IVF-Flat and product
   quantization also support owner filters. The [binary API](../../api/routers/binary.py)
   stores packed bits in SQL and searches the caller's rows by bit width.
4. [VecDB](../../vec_db/storage/vec_db.py) coordinates the [log](../../vec_db/storage/wal.py),
   [segments](../../vec_db/storage/segments.py), [exact scan](../../vec_db/storage/exact.py)
   and HNSW graph. See the [file inventory](../storage.md).
5. [Catalog](../../vec_db/catalog.py) isolates named collections by a trusted
   owner supplied by the embedding application. [Collection](../../vec_db/records.py)
   adds typed public keys, JSON filters, replacement, pages and batch reads.
   Compaction relocates physical slots. These APIs are embedded only.

The numbered files alongside this guide are archived design notes.
