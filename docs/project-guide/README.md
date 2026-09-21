# Cool Vec Project Guide

> Generated: 2026-09-21 from commit `6f47e7f`. Based on source inspection; the service was not started against PostgreSQL or Gemini.

## The five-file tour

Read these source files in order, then follow their guide links for detail.

| # | File | Why this one | Then look at |
| --- | --- | --- | --- |
| 1 | [main.py](../../main.py#L9) | Creates the embedder and shared vector database, then wires FastAPI. | [Startup](02-flow.md#startup) |
| 2 | [api/routers/vec.py](../../api/routers/vec.py#L23) | Shows how a text request becomes a vector write and a metadata transaction. | [Adding text](02-flow.md#adding-text) |
| 3 | [vec_db/storage/vec_db.py](../../vec_db/storage/vec_db.py#L39) | Coordinates the vector file and HNSW index. | [State and persistence](01-architecture.md#state-and-persistence) |
| 4 | [vec_db/storage/vec_store.py](../../vec_db/storage/vec_store.py#L110) | Implements physical IDs, binary layout, and mapped reads/writes. | [Storage folder](03-structure.md#storage) |
| 5 | [vec_db/models.py](../../vec_db/models.py#L8) | Connects user accounts and text metadata to numeric vector slots. | [Data model](01-architecture.md#data-model) |

## What this is

Cool Vec is a Python HTTP service that embeds text, stores vectors, and finds neighbors of an existing vector through its [vector routes](../../api/routers/vec.py#L23). Its clients register accounts and obtain bearer tokens through the [user routes](../../api/routers/user.py#L16). A [custom binary store](../../vec_db/storage/vec_store.py#L15), an [hnswlib wrapper](../../vec_db/storage/hnsw_index.py#L8), and [SQLAlchemy models](../../vec_db/models.py#L8) hold different parts of the data; they do not share a transaction.

## Run it

Use Python 3.12, uv, and an accessible PostgreSQL database: [runtime selection](../../.python-version#L1), [dependency manifest](../../pyproject.toml#L6), [database initialization](../../vec_db/database.py#L15). From the repository root, install the declared dependencies:

```bash
make install
```

Configure `DB_URI` and `SECRET_KEY` in your own environment or local `.env`. Optional settings are `GOOGLE_API_KEY`, `VEC_DB_PATH`, `ALGORITHM`, and `ACCESS_TOKEN_EXPIRE_MINUTES`; see the [configuration table](04-tech-stack.md#configuration). No credential values are reproduced here.

The intended entry point is `make dev`, but there are two fresh-checkout obstacles: `numpy` and `hnswlib` are imported but undeclared, and `DB_URI` is read before the package calls `load_dotenv`. A local launch workaround that supplies the missing packages and loads the environment before Python imports the application is:

```bash
uv run --with numpy --with hnswlib --env-file .env \
  uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

This is a suggested workaround, not a verified installation recipe or a change to the repository's dependencies. Building hnswlib may require a C++ toolchain; the [Docker builder](../../Dockerfile#L12) installs one. Lifespan startup [creates the SQL tables](../../main.py#L20); the database itself must already be accessible. The image's [health check](../../Dockerfile#L75) uses the generated `/docs` page.

For checks, CI runs `uv run pylint $(git ls-files '*.py')` after installing all groups, as shown in [pylint.yml](../../.github/workflows/pylint.yml#L20). `make test` currently references two untracked `/tmp` scripts, so this checkout has no reproducible storage test suite through that target: [Makefile:19](../../Makefile#L19). The [Postman collection](../postman_collection.json#L10) provides example requests, not comprehensive automated assertions.

## Reading order for this guide

1. [Architecture](01-architecture.md) — modules, contracts, persistence, and deployment.
2. [Flow](02-flow.md) — startup, every HTTP operation, shutdown, and build/CI.
3. [Structure](03-structure.md) — file responsibilities and callers.
4. [Tech stack](04-tech-stack.md) — runtime requirements, dependencies, configuration, and tools.
5. [Decisions](05-decisions.md) — evidence-backed interpretations and newcomer traps.

The [roadmap](../roadmap.md) describes future work. This guide describes the current implementation.

## Open questions

- Where are the original storage tests? The [test target](../../Makefile#L21) names files outside the repository; crash behavior and deployment were not exercised while producing this guide.
- What is the intended commit/recovery authority across SQL, the vector file, and HNSW? The current [insert sequence](../../api/routers/vec.py#L32) has independent writes, with no rollback or replay across them.
- Should users have isolated indexes or shared indexes with enforced filtering? [Similarity](../../api/routers/vec.py#L91) searches globally and only scopes the metadata lookup; [distance](../../api/routers/vec.py#L67) does not check vector ownership.
- How should a database detect a changed embedding model or provider? [Provider selection](../../main.py#L9) depends on configuration, while the [file header](../../vec_db/storage/vec_store.py#L68) records dimensions but no model identity.
- What are the supported HNSW version and reload guarantees? The [wrapper](../../vec_db/storage/hnsw_index.py#L48) loads a saved index but the [manifest](../../pyproject.toml#L7) does not declare hnswlib; empty-index behavior and post-load search settings remain unverified.
- Are multiple workers intended to be supported? The [entry point](../../main.py#L14) constructs process-local state, and the [write path](../../vec_db/storage/vec_store.py#L110) contains no synchronization.
