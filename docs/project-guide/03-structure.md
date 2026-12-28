> Historical note from the original prototype. Use the [current tour](README.md) for v2.

# Structure

## What lives where

This is one Python service, not a monorepo. [main.py](../../main.py#L6) composes the application; [api/](../../api/) contains authentication and HTTP handlers; [vec_db/](../../vec_db/) mixes embedding, SQL, and numerical concerns, with custom vector storage isolated in [vec_db/storage/](../../vec_db/storage/). Root build files and two GitHub Actions workflows provide development and container commands.

```text
main.py                  Application composition and lifespan
api/
  auth.py                Passwords and bearer-token identity
  routers/               User and vector endpoints
vec_db/
  database.py, models.py  SQL engine, sessions, and tables
  embeddings.py          Gemini and deterministic providers
  distance.py, types.py   Exact metrics and enum
  storage/               Binary storage and HNSW orchestration
docs/                    Existing plans, request examples, and this guide
.github/workflows/       Pylint and Docker publication
Dockerfile, Makefile     Build and run commands
pyproject.toml           Dependency and project declarations
```

## Root

| File | Responsibility | Key exports or declarations | Called by |
| --- | --- | --- | --- |
| [main.py](../../main.py#L9) | Creates providers/storage, mounts routers and CORS, creates SQL tables during lifespan. | `app`, `lifespan`, `embedder`, `vec_db` | Uvicorn via Makefile and Docker CMD |
| [pyproject.toml](../../pyproject.toml#L1) | Project metadata, minimum dependency versions, dev group, script declarations. | Project `vec-db-v0`, dev group | uv and build/install commands |
| [.python-version](../../.python-version#L1) | Selects Python 3.12. | Runtime selection | uv development environment |
| [Makefile](../../Makefile#L1) | Run, install, table creation, destructive cleanup/reset, tests, Docker. | `dev`, `start`, `init`, `install`, `test`, `clean`, `migrate`, `docker-build`, `docker-run` | Developers |
| [Dockerfile](../../Dockerfile#L6) | Builds production environment and configures runtime process/storage/health check. | Builder and runtime stages | Docker build and publication workflow |
| [.dockerignore](../../.dockerignore#L26) | Excludes local data, credentials, most documentation, and development files from build context. | Build context rules | Docker |
| [README.md](../../README.md#L1) | Existing overview and usage; some statements differ from source. | Human documentation | New users; compare [gotchas](05-decisions.md#gotchas) |

## API

| File | Responsibility | Key exports | Called by |
| --- | --- | --- | --- |
| [api/auth.py](../../api/auth.py#L16) | PBKDF2 hashes, JWT issuance, token decoding, username lookup. | `get_password_hash`, `verify_password`, `create_access_token`, `get_current_user` | User routes and protected vector dependencies |
| [api/__init__.py](../../api/__init__.py) | Empty package marker. | None | Python package importer |

## Routers

| File | Responsibility | Key exports | Called by |
| --- | --- | --- | --- |
| [api/routers/user.py](../../api/routers/user.py#L9) | Signup and OAuth2 form login. | `router`, `UserSignup`, `signup`, `login` | Application router registration; FastAPI dispatch |
| [api/routers/vec.py](../../api/routers/vec.py#L9) | Text insertion, metadata deletion, exact distance, similar-vector lookup. | `router`, `VecAddRequest`, `get_vec_db`, `get_embedder`, four handlers | Application router registration; FastAPI dispatch |
| [api/routers/__init__.py](../../api/routers/__init__.py) | Empty package marker. | None | Python package importer |

## Vec DB

| File | Responsibility | Key exports | Called by |
| --- | --- | --- | --- |
| [vec_db/__init__.py](../../vec_db/__init__.py#L4) | Eagerly imports providers, SQL singleton, models, metrics, and storage; loads dotenv afterward. | `init_db`, `get_db`, models, metrics, providers, `VecDB` | Application and HTTP/auth imports; package imports |
| [vec_db/database.py](../../vec_db/database.py#L6) | Constructs singleton SQLAlchemy engine/session factory and creates tables. | `Base`, `Database`, `db` | Package facade and model declarations |
| [vec_db/models.py](../../vec_db/models.py#L8) | Defines accounts and text-to-slot ownership metadata. | `User`, `Metadata` | Auth and user/vector routes |
| [vec_db/embeddings.py](../../vec_db/embeddings.py#L10) | Provider interface, whole-text hash vectors, and Gemini requests. | `EmbeddingProvider`, `SimpleWordEmbedder`, `GeminiEmbeddingProvider` | Application selection; vector add handler |
| [vec_db/distance.py](../../vec_db/distance.py#L6) | Pure Python exact distance calculations. | `dot`, `norm`, `get_distance` | Distance handler through package facade |
| [vec_db/types.py](../../vec_db/types.py#L4) | Names the three exact-distance choices. | `DistanceMetric` | Models, distance functions, vector routes |

## Storage

| File | Responsibility | Key exports | Called by |
| --- | --- | --- | --- |
| [vec_db/storage/__init__.py](../../vec_db/storage/__init__.py#L2) | Re-exports storage classes. | `VecStore`, `HNSWIndex`, `VecDB` | Package facade and vector routes |
| [vec_db/storage/vec_db.py](../../vec_db/storage/vec_db.py#L11) | Coordinates vector appends, graph insertion/saving, search result conversion, and close. | `VecDB`: `add`, `get`, `get_batch`, `search`, `close`, `count` | Application construction and vector routes |
| [vec_db/storage/vec_store.py](../../vec_db/storage/vec_store.py#L15) | Creates/opens the binary format, maps a NumPy array, appends and retrieves slots. | `VecStore`, `MAGIC`, `VERSION`, `HEADER_SIZE`, `DTYPE_FLOAT32` | VecDB |
| [vec_db/storage/hnsw_index.py](../../vec_db/storage/hnsw_index.py#L8) | Wraps native graph construction, add/query, save/load. | `HNSWIndex`: `add`, `add_batch`, `search`, `save`, `load` | VecDB; wrapper batch method has no application caller |

## Workflows

| File | Responsibility | Key declarations | Called by |
| --- | --- | --- | --- |
| [.github/workflows/pylint.yml](../../.github/workflows/pylint.yml#L3) | Sets up uv/Python, installs all dependency groups, lints tracked Python files. | `lint` job | Push and pull-request events |
| [.github/workflows/docker-publish.yml](../../.github/workflows/docker-publish.yml#L3) | Logs into Docker Hub, derives tags, builds/pushes an amd64 image with layer caching. | `docker` job | Pushes to main and version tags |

## Docs

| File | Responsibility | Key contents | Used by |
| --- | --- | --- | --- |
| [docs/storage.md](../storage.md#L1) | Earlier storage design notes; several details are stale. | Proposed header/layout, storage rationale | Maintainers; compare [decisions](05-decisions.md#gotchas) |
| [docs/postman_collection.json](../postman_collection.json#L1) | Example HTTP requests and login-token capture. | Signup, login, add, delete, distance | Postman users; no similarity request or substantive assertions |
| [docs/roadmap.md](../roadmap.md#L1) | Future improvements, not implemented behavior. | 31 ordered roadmap items | Planning |
| [docs/project-guide/README.md](README.md) | Entry point for this source-backed guide. | Tour, run caveats, reading order, unresolved questions | Maintainers |

## Excluded

The lockfile is generated dependency resolution, not an additional source module. Generic ignore boilerplate and local environment values are not reproduced. There are no tracked test source files in the inspected 30-file revision; the only test target points outside the repository, and the two tracked workflows perform linting and image publication. See [Makefile:19](../../Makefile#L19) and [workflows](#workflows).
