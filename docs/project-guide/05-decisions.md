> Historical note from the original prototype. Use the [current tour](README.md) for v2.

# Decisions

These are interpretations of choices visible in the inspected code, not a reconstruction of the author's intent. Each item separates observed behavior from inferred rationale. Proposed changes belong in the [roadmap](../roadmap.md), not in the description of the current system.

## Separate numerical data from SQL metadata

- **What:** Raw vectors live in a custom file, search state in hnswlib, and accounts/text in SQL.
- **Evidence:** [VecDB construction](../../vec_db/storage/vec_db.py#L26) creates the two numerical stores; the [add route](../../api/routers/vec.py#L32) separately commits a Metadata row defined in [models.py:18](../../vec_db/models.py#L18).
- **Why, apparently:** Inferred: keep vector access mechanically simple while using relational storage for account and text queries. The older [storage plan](../storage.md#L166) explicitly places text and ownership outside the vector file.
- **Tradeoff:** Each store has a narrow role, but there is no transaction spanning them. Deletion, recovery, and authorization must coordinate data that cannot be joined or committed together by SQL alone.
- **Confidence:** Separation is confirmed by code and design notes; the full rationale is inferred.

## Use fixed-capacity memory-mapped storage

- **What:** A 36-byte header precedes a contiguous NumPy float32 array sized to capacity. A single-vector read returns a view into the mapping.
- **Evidence:** [File creation](../../vec_db/storage/vec_store.py#L34), [mapped array](../../vec_db/storage/vec_store.py#L99), [get and get_batch](../../vec_db/storage/vec_store.py#L131).
- **Why, apparently:** Confirmed in class/comments: memory mapping supports zero-copy reads and arithmetic slot access. Pre-sizing avoids resizing the mapping on each append.
- **Tradeoff:** Capacity is a hard limit, records cannot vary in dimension, and returned views are tied to the store's lifetime and are writable. Batch selection uses NumPy advanced indexing, so the single-row zero-copy claim should not be generalized to every read.
- **Confidence:** Mechanism and intent are supported by comments/code; operational performance has not been benchmarked here.

## Reuse physical slots as record IDs and graph labels

- **What:** Append returns the previous count, and that integer becomes the HNSW label and SQL `vec_id`.
- **Evidence:** [Slot allocation](../../vec_db/storage/vec_store.py#L119), [graph insertion](../../vec_db/storage/vec_db.py#L39), [metadata insertion](../../api/routers/vec.py#L35).
- **Why, apparently:** Inferred: eliminate an ID-to-location mapping and make direct lookup cheap.
- **Tradeoff:** Moving records during compaction would require preserving or translating references. Deleting only SQL metadata does not invalidate a physical ID, and SQL does not enforce uniqueness or existence of the referenced slot.
- **Confidence:** ID behavior is confirmed; motivation is inferred.

## Delegate approximate search to hnswlib

- **What:** `HNSWIndex` wraps native index creation, insertion, query, and save/load; the graph algorithm is not implemented in this repository.
- **Evidence:** [hnsw_index.py:8](../../vec_db/storage/hnsw_index.py#L8), [constructor defaults](../../vec_db/storage/hnsw_index.py#L11).
- **Why, apparently:** Inferred: obtain approximate search without implementing graph construction and traversal.
- **Tradeoff:** Runtime behavior, binary compatibility, and native build requirements depend on a package whose version is currently undeclared. Application code sets query `ef` before loading, but does not explicitly reapply it after load; the effective behavior should be verified against the chosen library version.
- **Confidence:** Delegation is confirmed; rationale and reload behavior beyond the wrapper are not established by this repository.

## Save the full index synchronously on every addition

- **What:** `VecDB.add` writes a slot, mutates HNSW, and saves the graph before returning.
- **Evidence:** [vec_db.py:39](../../vec_db/storage/vec_db.py#L39), [save_index call](../../vec_db/storage/hnsw_index.py#L44).
- **Why, apparently:** Inferred: keep persistence simple and avoid a background checkpoint worker.
- **Tradeoff:** The write cost includes a graph save on every insert. Saving directly to the final path has no atomic replacement protocol, and an error after the slot write leaves partial state. The SQL transaction is still a separate later step.
- **Confidence:** Ordering is confirmed; motivation is inferred. Crash behavior was not exercised.

## Select one embedding provider at startup

- **What:** Presence of a Gemini key selects the external provider; otherwise the app constructs a 3072-dimensional deterministic hash-based provider.
- **Evidence:** [main.py:9](../../main.py#L9), [local generation](../../vec_db/embeddings.py#L24), [Gemini call](../../vec_db/embeddings.py#L49).
- **Why, apparently:** Inferred: let a local demo run without external embedding credentials.
- **Tradeoff:** Hash vectors do not encode semantic similarity. Provider changes can mix incompatible vector spaces in the same dimension-compatible file; no embedding identity is stored in the header. A Gemini request failure does not trigger local fallback.
- **Confidence:** Selection and generation are confirmed; intended use as a demo fallback is inferred.

## Separate exact-distance preferences from approximate search

- **What:** The distance endpoint reads the user's metric, while the application constructs VecDB with its default cosine HNSW space.
- **Evidence:** [vec.py:73](../../api/routers/vec.py#L73), [distance.py:14](../../vec_db/distance.py#L14), [main.py:14](../../main.py#L14), [VecDB default](../../vec_db/storage/vec_db.py#L19).
- **Why, apparently:** Inferred: support exploratory pairwise distance calculations without maintaining several indexes.
- **Tradeoff:** A user's preferred metric does not change neighbor ranking. No current user endpoint exposes preference updates, despite the field existing in the model.
- **Confidence:** Behavior is confirmed; rationale is inferred.

## Share resources through module globals and app state

- **What:** SQL's singleton is constructed during import; main creates a shared embedder/VecDB and puts them on `app.state` for route dependencies.
- **Evidence:** [database.py:34](../../vec_db/database.py#L34), [main.py:14](../../main.py#L14), [main.py:37](../../main.py#L37), [route dependencies](../../api/routers/vec.py#L15).
- **Why, apparently:** Inferred: avoid rebuilding heavyweight resources for every request.
- **Tradeoff:** Importing even a storage submodule first executes the parent package, so the storage package is coupled to SQL configuration and other imports. Multiple server workers would have separate resource instances, while requests in one process can share mutable state without application-level synchronization.
- **Confidence:** Resource placement is confirmed; motivation is inferred.

## Use a two-stage non-root container

- **What:** Build with a compiler toolchain, then copy the environment into a runtime stage with libstdc++, a non-root user, and a persistent data directory.
- **Evidence:** [Dockerfile:6](../../Dockerfile#L6), [Dockerfile:40](../../Dockerfile#L40), [Dockerfile:63](../../Dockerfile#L63).
- **Why, apparently:** Comments explicitly distinguish build requirements from a minimal runtime and identify hnswlib's native requirements.
- **Tradeoff:** The image still depends on external PostgreSQL and environment injection. The `/docs` health check checks HTTP responsiveness, not consistency of SQL rows, vector slots, and graph state. Latest uv and an unpinned image digest also leave some build inputs mutable.
- **Confidence:** Intent is documented in Dockerfile comments; actual image execution was not verified for this guide.

## Gotchas

| Trap | Actual behavior and evidence |
| --- | --- |
| Fresh dependency installation does not supply every import | NumPy and hnswlib are imported by [storage](../../vec_db/storage/hnsw_index.py#L5), but absent from the [manifest](../../pyproject.toml#L7). |
| A `.env` file alone may not get the app through import | The package imports the [database singleton](../../vec_db/__init__.py#L5) before calling dotenv; [database.py:18](../../vec_db/database.py#L18) already requires `DB_URI`. |
| The storage plan has the wrong binary offsets for current files | [docs/storage.md:23](../storage.md#L23) describes 32 bytes and different magic; [vec_store.py:8](../../vec_db/storage/vec_store.py#L8) and [header encoding](../../vec_db/storage/vec_store.py#L68) implement 36 bytes. |
| A deleted index does not automatically rebuild | The old [plan](../storage.md#L17) describes rebuildability, but [startup](../../vec_db/storage/vec_db.py#L33) simply leaves a fresh empty graph when the file is absent. |
| The old crash-safety advice is not a write-ahead log | [storage.md:130](../storage.md#L130) suggests publishing the count before vector data. A count alone cannot replay data and can expose an unwritten slot; the [actual append path](../../vec_db/storage/vec_store.py#L119) has no WAL or cross-store recovery protocol. |
| The header update and mapping flush are different IO paths | [add](../../vec_db/storage/vec_store.py#L125) writes the count through a buffered file object and then flushes mmap; it does not explicitly flush that file buffer there. Do not infer acknowledged-write durability from the `flush` name alone. |
| Delete is metadata deletion, not vector deletion | [The handler](../../api/routers/vec.py#L41) only deletes one matching SQL row. No tombstone marks the binary slot or HNSW label inactive. |
| Authentication is not complete vector isolation | [Similarity](../../api/routers/vec.py#L91) returns global result IDs/distances even when the caller's text lookup has no match. [Distance](../../api/routers/vec.py#L67) reads requested slots without ownership checks. |
| Sessions are not explicitly closed by dependency teardown | [get_session](../../vec_db/database.py#L29) returns a Session directly; no generator/finally closes it, and handlers do not close it. |
| The Postman collection is not a comprehensive test suite | [Login's script](../postman_collection.json#L38) captures a token; the [vector examples](../postman_collection.json#L87) cover add/delete/distance but omit similarity and contain no substantive assertions. |
| `make test` depends on files not in the checkout | [Makefile:21](../../Makefile#L21) references two `/tmp` scripts. Neither tracked CI workflow runs a behavioral suite. |
| Maintenance commands can desynchronize stores | [make clean](../../Makefile#L23) removes local numerical files without SQL rows; [make migrate](../../Makefile#L27) drops metadata without resetting numerical files. These are destructive reset commands, not coordinated migrations. |
| Console-script declarations are not the working Make recipes | [pyproject.toml:19](../../pyproject.toml#L19) contains shell-like values, and its init entry refers to a callable absent from [main.py](../../main.py#L1). Follow the [Makefile](../../Makefile#L4) when tracing actual commands. |
| An empty string behaves differently across providers | [Local embedding](../../vec_db/embeddings.py#L31) returns a zero vector, while [Gemini provider](../../vec_db/embeddings.py#L49) returns an empty list, which fails the store's [shape check](../../vec_db/storage/vec_store.py#L115). |
| Import-time authentication defaults are development-oriented | [auth.py:12](../../api/auth.py#L12) contains a development signing fallback and a 3000-minute default token lifetime. Provide explicit deployment settings; no fallback secret value is reproduced here. |

## Conventions

- Modules, classes, and most methods have docstrings and type hints; targeted Pylint suppressions appear near code that needs them. Examples: [VecStore](../../vec_db/storage/vec_store.py#L15) and [HNSWIndex](../../vec_db/storage/hnsw_index.py#L11). CI lints tracked Python files via [pylint.yml:23](../../.github/workflows/pylint.yml#L23).
- Routers use explicit prefixes, dependency injection, and Pydantic body models: [user.py:9](../../api/routers/user.py#L9), [vec.py:9](../../api/routers/vec.py#L9). Most handlers are synchronous; the authentication dependency is async while still performing a synchronous SQL lookup: [auth.py:34](../../api/auth.py#L34).
- The package facade centralizes imports and aliases `get_db`/`init_db` to singleton methods: [vec_db/__init__.py:13](../../vec_db/__init__.py#L13). Follow that import path when investigating side effects, rather than assuming an imported class is independent.

Unresolved intent and unverified runtime details are collected in the [index's open questions](README.md#open-questions).
