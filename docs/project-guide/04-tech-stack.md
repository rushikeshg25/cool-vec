> Historical note from the original prototype. Use the [current tour](README.md) for v2.

# Tech Stack

## Languages and runtimes

| Language or runtime | Version | Declared at |
| --- | --- | --- |
| Python application | Minimum 3.12; local selection 3.12 | [pyproject.toml:6](../../pyproject.toml#L6), [.python-version:1](../../.python-version#L1) |
| Container Python | `python:3.12-slim`, no digest pin | [Dockerfile:6](../../Dockerfile#L6), [Dockerfile:40](../../Dockerfile#L40) |
| CI Python | 3.12 | [pylint.yml:17](../../.github/workflows/pylint.yml#L17) |
| Native numerical extension | hnswlib imported; version undeclared | [hnsw_index.py:5](../../vec_db/storage/hnsw_index.py#L5); C++ build tools in [Dockerfile:12](../../Dockerfile#L12) |

Python is the authored application language. TOML, YAML, Dockerfile syntax, Make recipes, Markdown, and a Postman JSON collection supply configuration and documentation; no custom C++ implementation is tracked. The README's Python 3.10 minimum differs from the [manifest's 3.12 requirement](../../pyproject.toml#L6).

## Frameworks and major libraries

Versions below are declared lower bounds, not exact pins. The tracked lockfile supplies resolved versions for declared dependencies; NumPy and hnswlib have no declared versions in the inspected manifest.

| Library | Version declaration | Used for | Used in |
| --- | --- | --- | --- |
| FastAPI | [>=0.135.1](../../pyproject.toml#L12) | HTTP routing, dependency injection, generated docs, CORS integration | [main.py:4](../../main.py#L4), [vector router](../../api/routers/vec.py#L2) |
| Uvicorn | [>=0.42.0](../../pyproject.toml#L13) | ASGI application server | [Makefile:4](../../Makefile#L4), [Dockerfile:80](../../Dockerfile#L80) |
| Pydantic | No direct declaration in [dependency list](../../pyproject.toml#L7); supplied transitively | Request body schemas | [user.py:4](../../api/routers/user.py#L4), [vec.py:3](../../api/routers/vec.py#L3) |
| SQLAlchemy | [>=2.0.0](../../pyproject.toml#L10) | Engine, sessions, ORM models, table creation | [database.py:3](../../vec_db/database.py#L3), [models.py:3](../../vec_db/models.py#L3) |
| psycopg2-binary | [>=2.9.0](../../pyproject.toml#L11) | PostgreSQL driver for the intended SQLAlchemy deployment | [database.py:18](../../vec_db/database.py#L18), [README prerequisites](../../README.md#L45) |
| google-genai | [>=1.0.0](../../pyproject.toml#L9) | Gemini embedding client | [embeddings.py:37](../../vec_db/embeddings.py#L37) |
| python-dotenv | [>=1.0.0](../../pyproject.toml#L8) | Local environment loading | [vec_db/__init__.py:11](../../vec_db/__init__.py#L11) |
| python-jose with cryptography extra | [>=3.3.0](../../pyproject.toml#L14) | JWT encode/decode | [auth.py:5](../../api/auth.py#L5), [auth.py:27](../../api/auth.py#L27) |
| Passlib | [>=1.7.4](../../pyproject.toml#L15) | PBKDF2-SHA256 password hashes | [auth.py:16](../../api/auth.py#L16) |
| python-multipart | [>=0.0.22](../../pyproject.toml#L16) | Form parsing used by OAuth2 password login | [user.py:31](../../api/routers/user.py#L31) |
| NumPy | Missing from [declared dependencies](../../pyproject.toml#L7) | Float32 conversion, mapped array view, batches | [vec_store.py:7](../../vec_db/storage/vec_store.py#L7), [vec_store.py:99](../../vec_db/storage/vec_store.py#L99) |
| hnswlib | Missing from [declared dependencies](../../pyproject.toml#L7) | Approximate nearest-neighbor graph, serialization | [hnsw_index.py:5](../../vec_db/storage/hnsw_index.py#L5), [hnsw_index.py:25](../../vec_db/storage/hnsw_index.py#L25) |
| Python standard library | Follows Python runtime | mmap/struct binary IO; hashlib/random fallback vectors; datetime token timestamps; math distances | [vec_store.py:2](../../vec_db/storage/vec_store.py#L2), [embeddings.py:2](../../vec_db/embeddings.py#L2), [distance.py:2](../../vec_db/distance.py#L2) |

## Data and infrastructure

| Service or state | Role | Configured at |
| --- | --- | --- |
| PostgreSQL | Account and text metadata tables; server version not specified | [database.py:18](../../vec_db/database.py#L18), [models.py:8](../../vec_db/models.py#L8) |
| Local vector file | Fixed-capacity float32 rows and binary header | [vec_store.py:34](../../vec_db/storage/vec_store.py#L34) |
| Local HNSW index file | Saved native graph, reloaded at startup | [vec_db.py:33](../../vec_db/storage/vec_db.py#L33), [vec_db.py:62](../../vec_db/storage/vec_db.py#L62) |
| Gemini API | Optional external embeddings; default model `gemini-embedding-001` | [embeddings.py:40](../../vec_db/embeddings.py#L40) |
| Docker filesystem volume | Persistence for the application's vector/index directory | [Dockerfile:63](../../Dockerfile#L63), [Makefile:45](../../Makefile#L45) |
| Docker Hub | Published image destination, not an application runtime | [docker-publish.yml:25](../../.github/workflows/docker-publish.yml#L25) |

## Configuration

Names and behavior only; credential values and `.env` contents are intentionally omitted.

| Setting | Role and current behavior | Read at |
| --- | --- | --- |
| `DB_URI` | Required SQLAlchemy URI; read during package import before dotenv | [database.py:18](../../vec_db/database.py#L18) |
| `SECRET_KEY` | JWT signing configuration; code has a hard-coded development fallback | [auth.py:12](../../api/auth.py#L12) |
| `ALGORITHM` | JWT algorithm; defaults to HS256 | [auth.py:13](../../api/auth.py#L13) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Integer token lifetime; code default is 3000 minutes | [auth.py:14](../../api/auth.py#L14) |
| `GOOGLE_API_KEY` | Selects Gemini when configured; otherwise startup selects local hash vectors | [main.py:10](../../main.py#L10), [embeddings.py:43](../../vec_db/embeddings.py#L43) |
| `VEC_DB_PATH` | Vector/index directory; app default is `./data`, container default is `/app/data` | [main.py:15](../../main.py#L15), [Dockerfile:45](../../Dockerfile#L45) |

Dimensions and capacity are fixed in [main.py:16](../../main.py#L16), not environment settings. HNSW constructor defaults are cosine space, `M=32`, construction `ef=200`, and query `ef=50`, as declared in [hnsw_index.py:11](../../vec_db/storage/hnsw_index.py#L11). The app does not expose those settings as HTTP options.

## Tooling

| Tool | Role and version declaration | Configured at |
| --- | --- | --- |
| uv | Dependency synchronization and command execution; CI and Docker use latest uv rather than a fixed release | [Makefile:4](../../Makefile#L4), [pylint.yml:11](../../.github/workflows/pylint.yml#L11), [Dockerfile:19](../../Dockerfile#L19) |
| Pylint | Static linting, >=4.0.5 | [pyproject.toml:28](../../pyproject.toml#L28), [pylint.yml:23](../../.github/workflows/pylint.yml#L23) |
| Make | Developer entry points; version unspecified | [Makefile:1](../../Makefile#L1) |
| Docker/Buildx | Two-stage image build; setup-buildx action v3 and build-push action v6 | [Dockerfile:6](../../Dockerfile#L6), [docker-publish.yml:22](../../.github/workflows/docker-publish.yml#L22), [docker-publish.yml:43](../../.github/workflows/docker-publish.yml#L43) |
| GitHub Actions | Ubuntu runners, checkout v4, setup-uv v5, Docker login v3, metadata v5 | [pylint.yml:7](../../.github/workflows/pylint.yml#L7), [docker-publish.yml:19](../../.github/workflows/docker-publish.yml#L19) |
| Postman | Example request collection; client version unspecified | [postman_collection.json:1](../postman_collection.json#L1) |
| Storage test command | Two Python scripts in `/tmp`; no tracked test runner dependency or test source suite | [Makefile:19](../../Makefile#L19), [pyproject.toml:28](../../pyproject.toml#L28) |

## Notes

- The manifest's `[project.scripts]` entries contain shell command strings instead of ordinary Python callable entry points; `[tool.scripts]` is configuration text with no caller established in this repository. Use the actual [Makefile commands](../../Makefile#L4) when tracing execution. [pyproject.toml:19](../../pyproject.toml#L19).
- The Docker builder comments anticipate compiling hnswlib, but installing the declared dependencies does not request that package. The container recipe alone does not establish a working runtime. [Dockerfile:12](../../Dockerfile#L12), [pyproject.toml:7](../../pyproject.toml#L7).
- Image publication targets only `linux/amd64`; the workflow does not run the image against PostgreSQL or deploy it. [docker-publish.yml:43](../../.github/workflows/docker-publish.yml#L43).

See [decisions and gotchas](05-decisions.md) for the practical implications.
