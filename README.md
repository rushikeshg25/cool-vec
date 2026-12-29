# Cool Vector DB

See the [project tour](docs/project-guide/README.md), [v2 storage guide](docs/storage.md) and [authenticated example](docs/api-demo.md).

## Try Flavor Lab

Run `make demo` with uv installed, then open [Flavor Lab](http://127.0.0.1:8787).
No SQL service, sign-in, model download or API key is required. Each dish
has four sample ratings from 0 to 10. The photos are generated illustrations.
Cool Vec searches the ratings for heat, sweetness, tang and crunch.

1. Start with `[7, 4, 3, 8]`. The nearest dish is Korean fried chicken.
   Select **See the math** to check the distance of √2.
2. Lower Crunch from 8 to 2. Chili ramen moves to first place.
   Click any menu result to compare it with your preferences.
3. Try `[4, 4, 3, 8]`. Manhattan picks Korean fried chicken because it
   adds the gaps directly. Euclidean picks the double cheeseburger.
   The menu uses an exact scan. Change the scoring rule above the menu to
   compare straight-line distance (Euclidean), proportions (cosine) or
   weighted intensity (dot product). The last two display higher-is-better
   scores. Dishes with equal scores share the same rank.
4. Open **Compare searches** and select **Try a harder example**. Compare
   the top five exact and HNSW results, then widen the graph search.
   The overlap counts matching IDs. When different choices tie for fifth,
   the demo labels them as equally good after checking their exact scores.
   The larger dataset uses 100 seeded variations per dish. The comparison
   uses a small graph with M=4, construction ef=40 and search ef=5 or 50.
   Each timing is the median of nine warm searches on the temporary index.
   These toy examples illustrate recall and timing, not production throughput.

## Try Orbit

Open the [text demo](http://127.0.0.1:8787/orbit.html) from the same server.
Try **hot lava**, switch from Exact to HNSW, or tap a planet to search by
example. **Add or edit** changes the current tab until you refresh it.

The offline encoder uses TF-IDF, so shared words matter more than synonyms.
To enable a second option in the source menu, set environment variables
for the local server before starting it. Keep keys out of browser code and Git.

- `ORBIT_API_KEY` enables OpenAI text-embedding-3-small.
- `ORBIT_PROXY_PORT`, `ORBIT_PROXY_MODEL` and optionally `ORBIT_PROXY_KEY`
  enable an embeddings-compatible local CLI proxy. It must accept batched
  `POST /v1/embeddings` over HTTP on 127.0.0.1. Chat-only proxies won't work.

Only selecting a provider sends text to it. Each search sends all descriptions
and the query. A proxy can forward them upstream. Provider costs may apply.
Run this demo on a trusted computer only. Keep it bound to loopback.

## Overview

A high-performance, minimalist vector database implementation featuring custom binary storage, memory-mapped I/O, and HNSW-based approximate nearest neighbor search. This project is built with FastAPI for the API layer and PostgreSQL for metadata and user management.

## Key Features

- Custom binary vector storage with 40-byte header and O(1) random access.
- Memory-mapped (mmap) vector retrieval with copied results safe to use after close.
- HNSW (Hierarchical Navigable Small World) indexing for fast approximate kNN search.
- JWT-based authentication for secure multi-user access.
- Gemini embeddings or an explicit deterministic demo fixture.
- Automated API testing via a comprehensive Postman collection.

## Architecture

The system is divided into three primary layers:

1.  **API Layer**: FastAPI handles routing, JWT authentication, and request/response validation.
2.  **Storage Layer**: A custom binary store handles the raw vector data (`vectors.bin`) and search indexing (`hnsw.index`).
3.  **Metadata Layer**: PostgreSQL stores user profiles, preferences, and text metadata associated with each vector ID.

## Storage Specification (`vectors.bin`)

Vectors are stored in a flat binary file with a persistent 40-byte header.

### Header Anatomy

| Offset | Size | Field | Type | Description |
| :--- | :--- | :--- | :--- | :--- |
| 0-7 | 8 B | magic | bytes | `b'COOLVEC\x00'` |
| 8-11 | 4 B | version | uint32 | `2` |
| 12-19 | 8 B | n_vecs | uint64 | Current vector count |
| 20-27 | 8 B | dim | uint64 | Vector dimensionality (e.g., 3072) |
| 28-31 | 4 B | dtype | uint32 | `0` (float32) |
| 32-35 | 4 B | capacity| uint32 | Maximum vector capacity |
| 36-39 | 4 B | header CRC32 | uint32 | Checksum of bytes 0 through 35 |

### Vector Data Region

Starting at offset 40, vectors are stored contiguously without padding. The byte offset for vector `i` is calculated as: `40 + i * dim * 4`.

A table of little-endian CRC32 values follows the reserved vector region, one
per slot. Opening verifies file length, header and all published rows. Damage
to primary data stops startup. Restore a verified backup before continuing.
Version 1 has no checksum evidence. Keep the original files and SQL snapshot,
export live records with the matching old release offline, verify their IDs and
provenance, and import into a fresh version 2 directory. There is no automatic
in-place migration. Re-embedding from verified source text is safest when
the old count or embedding identity is uncertain.

## Getting Started

### Prerequisites

- Python 3.12+, uv and a C++ compiler with Python development headers for hnswlib
- PostgreSQL
- Google API key for Gemini, or explicit demo mode for offline testing

### Installation

```bash
# Clone the repository
git clone https://github.com/rushikeshg25/cool-vec.git
cd cool-vec

# Install dependencies
make install
```

### Configuration

Start from the project root. Exported variables override settings in the local `.env` file.

```env
DB_URI=postgresql://user:password@localhost:5432/mydb
EMBEDDING_PROVIDER=gemini
GOOGLE_API_KEY=your_google_api_key
SECRET_KEY=
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30
VEC_DB_PATH=./data
```

Set `SECRET_KEY` to a private random value generated with `python -c "import secrets; print(secrets.token_hex(32))"`. The service requires at least 32 bytes. Tokens expire after 30 minutes by default.

### Initialization

```bash
make init
```

## Development Scripts

The included `Makefile` provides shortcuts for common operations:

- `make dev`: Start the FastAPI server with hot-reloading on `127.0.0.1:8000`.
- `make start`: Start the server for production deployment.
- `make init`: Create required PostgreSQL tables.
- `make test`: Run the same pytest suite as CI with temporary files and local fixtures. No credentials or running services are required.
- `make clean`: Delete local vector data (`./data` directory).
- `make migrate`: Reset the metadata schema (destructive).

## API Endpoints

### Authentication

#### POST `/user/signup`
Creates a new user account.
- **Body**: `{"username": "...", "password": "..."}`

#### POST `/user/login`
Authenticates user and returns a JWT token.
- **Body**: `username=...&password=...` (Form Data)

### Vector Operations

#### POST `/vec/add`
Embeds text and stores the resulting vector.
- **Headers**: `Authorization: Bearer <token>`
- **Body**: `{"text": "Your document content here"}`

#### POST `/vec/similarity`
Finds the top-k most similar vectors to a specified vector ID.
- **Headers**: `Authorization: Bearer <token>`
- **Query Params**: `vec_id=(int)`, `k=(int, default 5)`
- **Response**: Sorted list of results with IDs, distances, and text.

#### POST `/vec/distance`
Calculates the exact distance between two vector IDs using the user's preferred metric.
- **Headers**: `Authorization: Bearer <token>`
- **Query Params**: `id1=(int)`, `id2=(int)`

#### DELETE `/vec/{vec_id}`
Deletes owned metadata and persists a deletion marker. Repeating a delete returns 404. Deleted slots stay allocated and are excluded from database reads and searches.

## Examples

### Adding a Vector
```bash
curl -X POST "http://127.0.0.1:8000/vec/add" \
     -H "Authorization: Bearer <your_token>" \
     -H "Content-Type: application/json" \
     -d '{"text": "The quick brown fox jumps over the lazy dog."}'
```

### Similarity Search
```bash
curl -X POST "http://127.0.0.1:8000/vec/similarity?vec_id=0&k=3" \
     -H "Authorization: Bearer <your_token>"
```

### Storage writes

An append flushes the row before synchronizing its count. A failed synchronization
requires reopening the store before retrying. Back up existing files before
upgrading and inspect any disagreement between the index and the stored row count.

Use one Linux worker per storage path on a local filesystem with advisory locking. Open the database after forking. A second writer fails fast. Requests share a reentrant lock covering row access, graph operations and close.

Text must contain a non-space character and fit within 32,768 characters.
Embeddings must match the configured dimension and contain finite float32 values.
Cosine requires nonzero vectors. Lower scores are closer. Cosine uses one minus
normalized similarity, L2 uses ordinary Euclidean distance and inner product uses
negative dot product. The service ranks only the authenticated user’s records by exact distance using their selected metric. This scans their eligible rows. Set approximate=true in the query body or similarity URL for opt-in HNSW. It collects eligible IDs in memory and reranks candidates exactly. Small sets, incompatible metrics and incomplete candidates fall back to exact search.

Choose a scoring rule per request with `"metric": "euclidean"` in the
`/vec/query` JSON body, or `?metric=euclidean` on `/vec/similarity` and
`/vec/distance`. Options are `cosine`, `euclidean`, `dot_product` (negative dot)
and `manhattan`. Omitting the option preserves the current default. An
override never changes the user preference or rebuilds a stored index.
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

### Binary vectors

In Flavor Lab, choose Hamming or Jaccard. A rating of five or more
turns a flavor on. Move a slider through five to see which bits change.

Use a separate directory for packed bits. Hamming counts positions that
differ. Jaccard distance divides that count by the number of positions
where either vector has a 1. Two all-zero vectors have distance zero.

```python
from vec_db import BinaryDB, BinaryMetric

with BinaryDB("data/flags", dim=4) as flags:
    key = flags.add([1, 0, 0, 1])
    print(flags.search([1, 1, 0, 1], metric=BinaryMetric.JACCARD))
    print(flags.get(key))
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

### Product quantization

Use `db.pq_search(query, k=5, parts=8, levels=16, rerank=4)` for Euclidean
or cosine retrieval. Each subvector gets a one-byte code pointing to its
nearest learned center. Parts may have unequal sizes. The search sums
per-part lookup tables and reranks up to `k * rerank` eligible candidates
with the original vectors. This preserves distance units and cutoffs, but
the shortlist can miss neighbors. Named collections support the same call.
For `POST /vec/query` choose `"strategy":"pq"` and optionally `"rerank":4`.
Default training uses up to eight parts and sixteen centers per part.

For a compact read-only snapshot, use `index = db.pq_snapshot()` on a
nonempty VecDB. An empty store returns `None`. After closing the store,
`index.search(query)` works from codes and codebooks alone and returns
estimated distances. The snapshot retains the rows visible when built,
including any later deleted rows. Keep it private and discard it on changes.
Live `pq_search` refreshes the snapshot as needed. `index.stats()` reports
array bytes including separate ID storage. PQ adds an in-memory index
alongside the original files and graph. Small datasets can cost more than
raw floats once codebooks are included.

### IVF-Flat

Use `db.ivf_search(query, k=5, nlist=16, nprobe=2)` on a VecDB or named
collection. The first call trains deterministic k-means on a bounded sample
and assigns live rows to inverted lists. Queries check the closest lists,
widening for sparse filters until they can return k rows or run out. Original
vectors supply exact scores within those lists. Probe all lists for an exact
result. Duplicate samples or small stores can yield fewer than `nlist` lists.
Pass a dictionary as `profile` to see list and candidate counts.

Send `"strategy":"ivf_flat","nprobe":2` to `POST /vec/query` with a vector or
text. The service requests 16 lists. Choose cosine or unweighted Euclidean.
Lists cover the live store. Ownership and filters apply before ranking.
Building runs under the store lock. The in-memory index is reused until
a write, visibility change, configuration change or reopen. Use exact search
for write-heavy workloads. Existing `approximate` requests still use HNSW.

Use `db.exact(query, k=10, eligible=ids, exclude=query_id)` for an exact scan over unique eligible IDs. It returns up to k rows in ascending distance and ID order. The default block size is 512 rows. The standalone `storage.exact.top_k` scan only needs a store.

### Commit and retry policy

Use a dedicated data directory paired with one metadata database. SQL commit
makes a service record visible. The writer lock covers the append and commit.
At startup and after an ambiguous failure the service checks SQL, quarantines
unmapped slots and refuses conflicting mappings. Quarantine does not erase or
reuse bytes. Restore both stores together. An embedded database opened directly
has no SQL visibility rules, so never share its directory with a service.
A timeout can follow a successful commit. On /vec/add and /vec/batch send
an optional Idempotency-Key header (1–128 visible ASCII characters). A key
is scoped to an account and operation. Identical retries return the saved
response even after deletion, without restoring the row. Changed text or order
returns 409. Receipts are retained for the account lifetime. Without a key
a retry can create duplicates.

### Embedding compatibility

Use `EMBEDDING_PROVIDER=demo` for offline tests only. Its repeatable hash vectors
have no semantic meaning. The service binds each directory to its provider,
model, dimension and normalization at open. Keep the provider fixed for the
process lifetime. For an unknown legacy collection or a model change, back up
both stores and re-embed the original text into a new directory with a matching
fresh metadata database. Never relabel existing vectors.

### Write-ahead recovery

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

### Engine benchmarks on Linux

```bash
uv run --frozen python benchmark.py > smoke.json
OPENBLAS_NUM_THREADS=1 uv run --frozen python benchmark.py --rows 10000 --dim 128 --queries 200 --warmup 20 --k 10 --ef 80 --stride 2 --interval 1000 > larger.json
```

Use the same seed, hardware, BLAS thread settings and configuration when comparing revisions.
Each run creates a fresh temporary database. Build time includes insertions and a
final checkpoint. Restart measures a clean reopen. Queries after the discarded
warm-up use the same eligible IDs for HNSW and exact search. Stride 1 measures
VecDB search, larger strides measure the native filter over every nth label.
Latency and QPS exclude the exact reference, HTTP, embedding and SQL.
Peak RSS includes generated data and interpreter overhead. Allocation uses
filesystem blocks. Payload write amplification divides raw rows, redo frames
and serialized graph snapshots by raw vector bytes. It excludes headers,
manifests, checksums outside the log and filesystem overhead. Physical device
writes require separate measurement.

### Existing PostgreSQL metadata

Each service database maps a global vector ID to exactly one owner. For an
existing schema, back up the database, stop writers and run
`uv run python -m vec_db.index_metadata` during a maintenance window. It locks
writes, checks for duplicate IDs and creates the unique ID and owner lookup
indexes in a transaction. A duplicate aborts the upgrade without deleting rows.
Existing indexes must match the required uniqueness, key order and full
table coverage. Repair any conflicting definition offline before retrying.
Resolve ownership against the backup before retrying. Fresh schemas include both
indexes. The destructive `make migrate` target is unrelated.

### Embedded use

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

### Query without inserting

Authenticated `POST /vec/query` accepts either `text` or a raw `vector` in the
configured embedding space. Example body for the active provider

```json
{"text":"tea","k":5,"text_prefix":"Recipe","max_distance":0.5,"fields":["id","text"]}
```

The optional `ids` filter and literal text prefix restrict the caller's eligible
records before exact scoring. Lower distances rank first. The inclusive cutoff
uses unrounded scores. Existing `/vec/similarity` still accepts a stored ID.
Embedded collections support `docs.query(vector, where={"tag": "tea"})` for
equality on top-level metadata fields.

### Batch writes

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

### Reclaim deleted slots

Close the named collection and call `catalog.compact("notes")`. This requires
temporary space for a second generation. It copies live rows in bounded groups,
rebuilds the index and mapping, checks the new generation, publishes its pointer
and retires the old files. Public IDs, reserved keys, ownership and live metadata
survive the move. The return value reports allocated bytes before and after.
An interruption around publication can leave an unused generation on disk.
Keep the collection directory private. Do not run this on service storage
or on a raw VecDB directory.

### Experimental Python HNSW

Run `OPENBLAS_NUM_THREADS=1 python -m experiments.compare_graph python` and
repeat with `native`. Both build a cosine graph with M=12, construction
breadth 64 and query breadth 50. On a local 1,000 × 64 fixture and 50 held-out
queries, the Python version achieved 86% recall@10, 1,895 queries/s and a
0.55 s build. The native backend achieved 96.8%, 28,947 queries/s and 0.04 s.
Observed process RSS deltas were 2,024 and 2,976 KiB respectively. Small RSS
deltas include allocator effects and are not estimates at scale.

The experimental implementation preserves a bidirectional path at each level
when pruning neighbors. It reconstructs from ordered inputs on load and deletion.
Its JSON files are independent of production indexes. Keep the native default.

### Precision and memory experiment

Run `OPENBLAS_NUM_THREADS=1 python -m experiments.precision ranking --rows 4000 --dim 256`.
Repeat in fresh processes with `store` and `graph` for separate memory measurements.
On this Linux machine, a seeded sample of 50 queries produced these results.

| Rows × dimensions | Store allocated / mapped RSS (KiB) | Graph allocated / process RSS increase (KiB) |
| --- | ---: | ---: |
| 1,000 × 64 | 256 / 256 | 520 / 3,724 |
| 4,000 × 256 | 4,020 / 4,016 | 5,080 / 8,856 |

Store RSS counts mapped file pages. Native graph RSS also includes allocator
and worker overhead. Disk allocation uses filesystem blocks.

| Encoding at 4,000 × 256 | Retained bytes | Recall@10 | Median query (µs) |
| --- | ---: | ---: | ---: |
| float32 | 4,096,000 | 100% | 157 |
| float16 | 2,048,000 | 100% | 1,102 |
| int8 and float32 scales | 1,040,000 | 98.2% | 272 |
| float16 and float32 rerank | 6,144,000 | 100% | 1,133 |
| int8 and float32 rerank | 5,136,000 | 100% | 318 |

The isolated experiment ranks unit vectors by dot product and optionally scores
the best 40 candidates again using original values. Timings include conversions
during scoring. Retained bytes exclude query scratch buffers. These encodings
are experimental and incompatible with the v2 float32 file layout. Keep
float32 as the default until the trade-offs are measured on application data.

See [bounded read measurements](docs/paging.md) for a reproducible Linux memory-pressure test and guidance on read lifetimes.

### Adopting older write-ahead logs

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

### Service dataset pairing

Fresh installations bind an empty SQL schema and a new vector directory at
startup. The service checks the dataset ID before recovery and reconciliation.
If either side is missing, restore the matching backup. Never point an
existing service at an unrelated empty database to reinitialize it.

For a legacy pair, stop writers, verify both backups and adopt the older
log first if needed. Independently verify the directory and SQL contents
belong together. Obtain the ID from the verified copy with
`python -c 'from pathlib import Path; from vec_db.storage.wal import position; print(position(Path("data/wal.json"))[5]["id"])'`.
With DB_URI configured for that pair, run
`uv run python -m api.service_store ./data --verified-id <id>` once.
This also covers an interrupted first initialization with a complete
vector store and empty service tables. It cannot replace an existing binding.

Fresh standalone stores default to cosine. Reopening without `space` uses the
metric in the WAL position. Supply the original metric explicitly to adopt
an older verified log. Conflicting metrics require a separate conversion
into a new store. Rebuilding an index never changes the stored metric.

### Service readiness and write failures

`GET /ready` checks the writer and SQL binding with a one-second response
deadline. A closed engine or an unavailable database returns 503. Restore
storage and restart the worker to recover a closed writer. Docker uses this
endpoint. Invalid input returns 422. A 507 capacity error occurs before
commit. A 507 disk error or 503 storage failure can follow a committed write.
Check the outcome before retrying to avoid duplicates.

Collection metadata and filters accept JSON objects with string keys at every
level and finite numbers. Filters require every selected top-level key to exist.
Null matches only null. Booleans differ from numbers, while 0 and 0.0 compare
equal. Nested objects match exactly regardless of key order. Array order matters.

### Offline backup and restore

Stop the writer and all SQL clients first. Use private, trusted storage with
room for a full copy (including sparse capacity). For a closed collection run
`python -m vec_db.backup export ROOT/collections/OWNER/NAME BUNDLE`, then
`python -m vec_db.backup restore BUNDLE ROOT/collections/OWNER/NEWNAME`.
Use new directories with existing parents. Keep bundles outside Git.

For a service, append `--service` to both commands and use the service data
directory in place of the collection. Set DB_URI to the source on export
and a **fresh empty** database on restore. Set COOL_VEC_BACKUP_KEY for both
commands to the same private Fernet key generated once with
`python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`.
Store it separately. User password hashes and SQL metadata are encrypted.
Vectors and collection files are plaintext. Checksums detect accidental
damage, not malicious changes. Restore only trusted backups. SQL commit
and directory rename cannot be atomic together. After an interrupted restore
use new empty targets. Verify readiness and sample queries before cutover.

### Service growth

New stores default to VEC_DB_CAPACITY=100000 and VEC_DB_GROW=false.
Set capacity to a positive integer up to 2147483647 before creation.
For a fixed v2 store, stop the writer, back up SQL and data, then restart with
VEC_DB_GROW=true. The existing primary sets the segment width. The manifest
keeps growth enabled on subsequent opens. Do not remove it. Budget roughly
width × (4 × dimension + 4) bytes per new segment, plus the WAL, graph
snapshot and a growing in-memory HNSW index. Allow extra RAM during rebuilds.
Deletion never frees physical slots. Check store.capacity_info() for live
rows and remaining provisioned slots. Fixed exhaustion returns 507.

### Publishing

After merging a stack, run Docker Publish from Actions on main once
(`gh workflow run docker-publish.yml --ref main`). Ordinary pushes run CI only.
Publication reruns both checks at the selected commit, pushes the full SHA
tag, and promotes its digest to main and latest only while that commit is
current. Retries reuse existing SHA tags. Push a vX.Y.Z tag for an explicit
X.Y.Z image without moving latest. PR checks receive no registry credentials.

### Writer statistics

Call `store.stats()` on an embedded VecDB, `collection.engine.stats()` or
`app.state.vec_db.stats()` inside the trusted service process. No tenant
endpoint exposes these totals. Row and WAL counters are current under the
writer lock. Allocated filesystem blocks for the active directory are cached
for two seconds or until growth. Index bytes measure the last on-disk graph.
Checkpoint age measures time since the last durable rotation and is null
before the first. Rebuild time covers the last successful rebuild in this
process. Reads can wait for an active write or checkpoint.

### Reading collection records

Use `page = notes.list_records(limit=50)`, then pass `after=page["next"]`
until next is None. Zero is a valid cursor. Pages follow lexical order of
JSON-encoded IDs, so strings and integers stay distinct. The cursor is
exclusive and survives compaction and deletion. Each page sees current
records. New keys before the cursor are skipped. Use
`notes.get_batch([0, "0", 0])` for ordered results with repeats and None
for missing or deleted keys. Both calls allow 1–128 records. IDs always
return. The default fields include metadata. Pass `fields=()` for IDs alone
or `fields=("vector", "metadata")` to include copied NumPy vectors.
