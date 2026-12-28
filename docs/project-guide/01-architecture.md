> Historical note from the original prototype. Use the [current tour](README.md) for v2.

# Architecture

## Overview

The HTTP layer owns authentication, embedding orchestration, and SQL metadata writes. `VecDB` coordinates two numerical stores: a memory-mapped vector file and an in-memory HNSW index with a saved file. The central design fact is that these stores have separate lifecycles: [the route commits SQL after VecDB returns](../../api/routers/vec.py#L32), and [VecDB writes the vector before saving the index](../../vec_db/storage/vec_db.py#L39).

```mermaid
flowchart LR
    Client -->|HTTP and bearer token| Routes[FastAPI routes]
    Routes -->|token| Auth[JWT authentication]
    Auth -->|username lookup| SQL[(PostgreSQL)]
    Routes -->|text| Embed[Embedding provider]
    Embed -->|optional embed_content call| Gemini[Gemini API]
    Routes -->|float vector or vector ID| DB[VecDB]
    DB -->|append or read slot| Store[VecStore]
    Store -->|mapped float32 data| Binary[(vectors.bin)]
    DB -->|add or query| HNSW[HNSWIndex]
    HNSW -->|save or load| Index[(hnsw.index)]
    Routes -->|metadata insert or lookup| SQL
```

## Components

| Module | Responsibility | Lives in | Talks to |
| --- | --- | --- | --- |
| Application composition | Chooses providers, creates shared state, registers routers and lifespan. | [Root](../../) — [main.py:9](../../main.py#L9) | Routers, VecDB, database initializer |
| Authentication | Password hashes, JWT creation/validation, user lookup. | [api/](../../api/) — [auth.py:16](../../api/auth.py#L16) | SQLAlchemy session and User |
| HTTP handlers | Validate request shapes, perform user operations, embed text, join search results to metadata. | [api/routers/](../../api/routers/) — [vec.py:23](../../api/routers/vec.py#L23) | Authentication, provider, VecDB, SQL |
| Embedding providers | Return a list of floats from text using Gemini or deterministic pseudo-random generation. | [vec_db/](../../vec_db/) — [embeddings.py:10](../../vec_db/embeddings.py#L10) | Gemini SDK when selected |
| SQL persistence | Engine/session construction and account/text models. | [vec_db/](../../vec_db/) — [database.py:15](../../vec_db/database.py#L15) | PostgreSQL via configured SQLAlchemy URI |
| Vector storage and search | Coordinate slots and graph labels; map binary data; wrap hnswlib. | [vec_db/storage/](../../vec_db/storage/) — [vec_db.py:26](../../vec_db/storage/vec_db.py#L26) | Local filesystem and hnswlib |
| Exact distance functions | Compute cosine distance, Euclidean distance, or negative dot product. | [vec_db/](../../vec_db/) — [distance.py:14](../../vec_db/distance.py#L14) | DistanceMetric enum |

## Boundaries and contracts

- **HTTP to handler:** Add accepts JSON with a `text` string; similarity accepts an existing `vec_id` and `k` between 1 and 100. There is no HTTP route for arbitrary query vectors or collection selection. [vec.py:11](../../api/routers/vec.py#L11), [vec.py:77](../../api/routers/vec.py#L77).
- **Authentication to handler:** Protected routes receive a User found from the token's username subject. This proves account identity, not ownership of every requested vector. [auth.py:34](../../api/auth.py#L34), [vec.py:59](../../api/routers/vec.py#L59).
- **Provider to VecDB:** A list of floats crosses this seam; the running application fixes dimensions to 3072. VecStore checks shape after float32 conversion. [main.py:9](../../main.py#L9), [vec_store.py:115](../../vec_db/storage/vec_store.py#L115).
- **VecDB to file and graph:** The returned integer is both a physical vector slot and an HNSW label. `search` returns dictionaries containing integer `id` and float `distance`; it has no user or metadata parameter. [vec_db.py:39](../../vec_db/storage/vec_db.py#L39), [vec_db.py:54](../../vec_db/storage/vec_db.py#L54).
- **SQL to vector file:** `Metadata.vec_id` is an ordinary integer referencing a slot by convention; no SQL foreign key or uniqueness constraint enforces that connection. [models.py:18](../../vec_db/models.py#L18).

## Data model

```mermaid
erDiagram
    USERS ||--o{ METADATA : owns
    VECTOR_SLOT ||..o{ METADATA : "logical vec_id reference"
    USERS {
        integer id PK
        string username UK
        string hashed_password
        enum distance_algo
    }
    METADATA {
        integer id PK
        integer user_id FK
        integer vec_id
        string text
        datetime created_at
    }
    VECTOR_SLOT {
        integer slot_index
        float32_array values
    }
```

`VECTOR_SLOT` is a conceptual row in a binary file, not a SQL table. The dashed relationship is an unenforced reference; duplicate metadata references are permitted by the declared schema.

| Entity | Stored in | Key fields | Defined at |
| --- | --- | --- | --- |
| User | SQL `users` | Unique username, password hash, preferred exact-distance metric | [models.py:8](../../vec_db/models.py#L8) |
| Metadata | SQL `metadata` | User foreign key, vector slot, original text, creation time | [models.py:18](../../vec_db/models.py#L18) |
| Store header | `vectors.bin` | Magic, version, count, dimensions, dtype, capacity | [vec_store.py:68](../../vec_db/storage/vec_store.py#L68) |
| Vector | `vectors.bin` | Float32 values at `36 + slot * dim * 4` | [vec_store.py:99](../../vec_db/storage/vec_store.py#L99) |
| Search graph | Memory and `hnsw.index` | Graph state managed by hnswlib, labels matching slots | [hnsw_index.py:25](../../vec_db/storage/hnsw_index.py#L25), [hnsw_index.py:44](../../vec_db/storage/hnsw_index.py#L44) |

## State and persistence

The header is 36 bytes, encoded with little-endian `<8sIQQII`; the vector view uses NumPy `float32`. New files are extended to `36 + capacity * dim * 4` bytes. With the application's 100,000-vector capacity and 3072 dimensions, logical file size is 1,228,800,036 bytes, before the separate HNSW index. Physical allocation depends on the filesystem. [vec_store.py:8](../../vec_db/storage/vec_store.py#L8), [vec_store.py:34](../../vec_db/storage/vec_store.py#L34), [main.py:14](../../main.py#L14).

Each append changes the mapped row, increments the in-memory count, writes the count through a buffered file handle, and flushes the mapping. There is no explicit file-handle flush at that point or `fsync` protocol covering all representations. HNSW is saved directly to its final filename on every addition. These operations are persistence mechanisms, not an atomic crash-recovery protocol. [vec_store.py:119](../../vec_db/storage/vec_store.py#L119), [vec_db.py:62](../../vec_db/storage/vec_db.py#L62).

Startup loads an existing index when found. If the vector file exists but the index does not, an empty index is created without replaying stored vectors. Neither startup nor insertion reconciles the SQL rows, vector count, and graph labels. Deletion removes only SQL metadata. [vec_db.py:26](../../vec_db/storage/vec_db.py#L26), [vec.py:41](../../api/routers/vec.py#L41).

## Deployment

```mermaid
graph LR
    Client[HTTP client] -->|port 8000| App[Uvicorn and FastAPI process]
    Env[Process environment] -->|configuration| App
    App -->|SQL connection| PG[(External PostgreSQL)]
    App -->|mapped vectors and saved index| Volume[(Mounted data directory)]
    App -->|optional HTTPS embedding request| Gemini[Gemini API]
```

The [Dockerfile](../../Dockerfile#L6) uses Python 3.12 builder/runtime stages, installs a C++ toolchain in the builder, copies the virtual environment, and runs as a non-root user. The [Makefile container command](../../Makefile#L45) injects `.env`, publishes port 8000, and mounts host `data` at `/app/data`. PostgreSQL is external to that command; no Compose topology is tracked. The [image command](../../Dockerfile#L80) runs Uvicorn without a worker-count override.

## Failure and scale

- **Startup/configuration:** Missing `DB_URI` fails during import, before the package's `.env` loader runs. Database connectivity is exercised when lifespan creates tables. [database.py:15](../../vec_db/database.py#L15), [vec_db/__init__.py:4](../../vec_db/__init__.py#L4), [main.py:23](../../main.py#L23).
- **Partial writes:** A vector can be written before an index-save or SQL-commit failure; no compensation spans those steps. [vec_db.py:39](../../vec_db/storage/vec_db.py#L39), [vec.py:32](../../api/routers/vec.py#L32).
- **Embedding errors:** Provider choice is made at startup. Application code does not switch to local embeddings after a Gemini error or implement an explicit retry policy; any SDK behavior is outside this repository. [main.py:10](../../main.py#L10), [embeddings.py:49](../../vec_db/embeddings.py#L49).
- **Request failures:** The routes explicitly translate missing slots to 404 and authentication failures to 401. Storage-full, shape, index, provider, and SQL failures generally propagate without route-specific translation. [vec.py:67](../../api/routers/vec.py#L67), [auth.py:34](../../api/auth.py#L34), [vec_store.py:110](../../vec_db/storage/vec_store.py#L110).
- **Resource lifecycle:** SQL sessions are returned directly, with no dependency teardown. Shutdown closes the vector store; the code has no explicit SQL engine disposal or background recovery task. [database.py:29](../../vec_db/database.py#L29), [main.py:20](../../main.py#L20).
- **Scaling limit:** Capacity is fixed, every insertion rewrites the graph file, and shared mutations have no locks. Multiple workers would construct independent counters and graph objects over the same configured paths; safe multi-writer behavior is not established. [main.py:14](../../main.py#L14), [vec_store.py:110](../../vec_db/storage/vec_store.py#L110), [vec_db.py:39](../../vec_db/storage/vec_db.py#L39).

Continue with the [runtime flows](02-flow.md) or the [file map](03-structure.md).
