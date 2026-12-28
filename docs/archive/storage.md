> Historical proposal. Use the [v2 guide](../storage.md) for recovery.

# Vector Database Storage Plan

## Project Overview

A personal vector database built from scratch using Gemini embeddings (`gemini-embedding-001`, 3072 dims). The system uses a flat binary file for vector storage, memory-mapped for zero-copy reads, and `hnswlib` for approximate nearest-neighbour search.

---

## File System Layout

```
mydb/
  vectors.bin        ← raw float32 vector store  (~12 GB at 1M vecs)
  hnsw.index         ← hnswlib HNSW graph (managed by hnswlib)
```

These two files are fully independent. You can delete and rebuild `hnsw.index` at any time without touching `vectors.bin`.

---

## `vectors.bin` — Full Anatomy

### Section 1: File Header (bytes 0–31, fixed 32 bytes)

Read once on open. Validated immediately. Never changes after creation — except `n_vecs`.

| Offset | Size | Field      | Type      | Value / Notes                        |
|--------|------|------------|-----------|--------------------------------------|
| 0–3    | 4 B  | magic      | bytes     | `b'MYDB'` — reject file if mismatch |
| 4–7    | 4 B  | version    | uint32 LE | `1`                                  |
| 8–15   | 8 B  | n_vecs     | uint64 LE | count of vectors written so far — updated on every `add()` |
| 16–23  | 8 B  | dim        | uint64 LE | `3072` — reject file if mismatch     |
| 24–27  | 4 B  | dtype      | uint32 LE | `0` = float32, `1` = int8            |
| 28–31  | 4 B  | capacity   | uint32 LE | max vectors (e.g. `1_000_000`)       |

**Total: 4 + 4 + 8 + 8 + 4 + 4 = 32 bytes**

### Section 2: Vector Data (offset 32 → last written vector)

A completely flat, unframed binary blob. No separators, no per-vector headers.

```
[ vector 0 ][ vector 1 ][ vector 2 ] ... [ vector N-1 ]
```

- Each vector = `dim × 4` bytes = `3072 × 4` = **12,288 bytes**
- Vector `i` is always at byte offset: `32 + i × dim × 4`
- Random access is O(1) — purely arithmetic, no scanning

### Section 3: Pre-allocated Empty Space (last written → EOF)

The file is punched to its full size at `init` time:

```
total_bytes = 32 + capacity × dim × 4
            = 32 + 1_000_000 × 3072 × 4
            ≈ 12 GB
```

Benefits:
- Every future `add()` is a pure memcpy — no `ftruncate`, no filesystem reallocation
- On ext4/APFS/NTFS: sparse file — disk blocks for zeros are not actually allocated until written
- Avoids fragmentation entirely

---

## Random Access Formula

```
offset(i) = 32 + i × dim × 4
```

| i | offset (bytes) |
|---|---------------|
| 0 | 32            |
| 1 | 12,320        |
| 2 | 24,608        |
| N | 32 + N × 12,288 |

---

## Size Reference

```
dim       = 3072          (gemini-embedding-001)
dtype     = float32       (4 bytes per float)
bytes/vec = 3072 × 4  =   12,288 bytes  (~12 KB per vector)

  10K  vectors  →    120 MB
 100K  vectors  →    1.2 GB
   1M  vectors  →   12.0 GB
```

At 1M vectors, 12 GB fits on any modern SSD. mmap means only the working set (recently queried vectors) actually lives in RAM.

---

## Lifecycle of a Write

```
add("some text")
  │
  ├─ 1. embedder.embed_text()        → List[float]  len=3072
  ├─ 2. arr[n] = vec                 → memcpy into mmap'd page
  ├─ 3. n += 1
  ├─ 4. header.n_vecs = n            → seek(8), write 8 bytes
  └─ 5. mm.flush()                   → msync to disk
```

Only two disk writes per `add()`:
- The vector itself (step 2)
- 8 bytes in the header to update `n_vecs` (step 4)

---

## Lifecycle of a Read

```
get(i)
  │
  └─ return arr[i]    → OS resolves mmap page, zero-copy
                         hot page (in RAM):  ~100 ns
                         cold page (on SSD): ~100 µs
```

No file seek. No `read()` syscall. The OS handles paging automatically.

---

## Crash Safety

**Risk:** crash between step 2 (vector written) and step 4 (header updated).

**Result:** A vector on disk that `n_vecs` doesn't count. It is a phantom write — harmless. That slot will be overwritten on the next `add()`. You never read past `n_vecs`.

**Stronger guarantee (optional future improvement):** Write `n_vecs` before the vector (write-ahead), not after.

---

## HNSW Index (`hnsw.index`)

Managed entirely by `hnswlib`. Stores the multi-level proximity graph used for approximate nearest-neighbour search.

| Setting         | Value  | Notes                                      |
|-----------------|--------|--------------------------------------------|
| space           | cosine | Gemini vectors are not unit-normalised     |
| dim             | 3072   |                                            |
| M               | 32     | Higher = better recall, more RAM           |
| ef_construction | 200    | Higher = better recall, slower build       |
| ef (query)      | 50     | Tune recall vs latency at query time       |

The index file is fully independent of `vectors.bin`. It can be deleted and rebuilt from scratch using the vectors already on disk.

---

## Embedding Notes (Gemini-specific)

- Model: `gemini-embedding-001`
- Output dim: **3072**
- Use `task_type="RETRIEVAL_DOCUMENT"` when inserting vectors
- Use `task_type="RETRIEVAL_QUERY"` when embedding search queries
- Similarity metric: **cosine** (not L2)

---

## What `vectors.bin` Does NOT Store

These belong outside the vector file, in a separate metadata store or sidecar JSON:

- Raw text / document content
- Timestamps, tags, user IDs
- Deleted / tombstoned vector flags
- The HNSW graph itself

Keep `vectors.bin` as a pure number store. Everything else is a concern for the layer above it.

---

## Implementation Checklist

- [ ] `_write_header(f, capacity, n_vecs, dim)` — writes all 32 bytes at offset 0
- [ ] `_read_header(f)` — reads and validates magic, version, dim, dtype, capacity
- [ ] `VecStore.__init__` — creates file if not exists, punches to full size, mmap's it, validates header
- [ ] `VecStore.add(vec)` — writes vector, increments n, updates header, flushes
- [ ] `VecStore.get(i)` — returns zero-copy mmap slice
- [ ] `VecStore.get_batch(ids)` — fancy numpy indexing
- [ ] `VecDB.add(text)` — embeds → store → hnsw index → save index
- [ ] `VecDB.search(query, k)` — embed query → hnsw knn → return ids + distances
- [ ] On open: assert magic, assert dim == 3072, assert dtype == 0