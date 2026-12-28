> Historical note from the original prototype. Use the [current tour](README.md) for v2.

# Flow

The headline lifecycle is Uvicorn import and lifespan startup, followed by an authenticated text insertion and JSON response. Start with [startup](#startup), then [adding text](#adding-text). Each numbered step links both to source and to its owner in the [file map](03-structure.md).

## Startup

```mermaid
flowchart TD
    U[Uvicorn imports main] --> P[Import vec_db package]
    P --> E[Import embedding providers]
    E --> D[Read DB_URI and create SQL engine]
    D --> M[Import models and storage]
    M --> Env[Load dotenv]
    Env --> A[Import HTTP routers and auth settings]
    A --> Select[Select embedder]
    Select --> Files[Open vector file and create or load graph]
    Files --> App[Configure app state and routers]
    App --> Life[Lifespan creates SQL tables]
    Life --> Ready[Serve HTTP requests]
```

1. **Import the entry point.** Development runs `uvicorn main:app --reload`; the container uses the same import target without reload. [Makefile:4](../../Makefile#L4), [Dockerfile:80](../../Dockerfile#L80) · [structure](03-structure.md#root).
2. **Initialize package dependencies.** Importing `vec_db` imports embedding providers, constructs the SQL singleton, registers models, and imports storage before calling `load_dotenv`. A missing process-level `DB_URI` can stop import before `.env` is read; engine construction is distinct from opening the later SQL connection. [vec_db/__init__.py:4](../../vec_db/__init__.py#L4), [database.py:15](../../vec_db/database.py#L15) · [structure](03-structure.md#vec-db).
3. **Load HTTP modules.** The user and vector routers import authentication helpers, whose JWT configuration is read at module scope. [main.py:7](../../main.py#L7) · [root structure](03-structure.md#root); [auth.py:12](../../api/auth.py#L12) · [API structure](03-structure.md#api).
4. **Choose an embedder.** A configured Gemini key selects Gemini; otherwise the app selects `SimpleWordEmbedder(dimension=3072)`. This is startup selection, not exception-driven fallback. [main.py:9](../../main.py#L9) · [structure](03-structure.md#root).
5. **Open numerical storage.** Construct `VecDB` with 3072 dimensions and capacity 100,000. It opens/creates `vectors.bin`, creates an HNSW index, and loads `hnsw.index` if present. There is no reconstruction from the vector file when the index is missing. [main.py:14](../../main.py#L14) · [root structure](03-structure.md#root); [vec_db.py:26](../../vec_db/storage/vec_db.py#L26) · [storage structure](03-structure.md#storage).
6. **Wire the application.** Attach storage/providers to `app.state`, configure CORS, and register `/user` and `/vec` routers. [main.py:27](../../main.py#L27) · [structure](03-structure.md#root).
7. **Enter lifespan and serve.** `init_db()` calls SQLAlchemy `create_all` before lifespan yields and requests are served. This creates tables, not a database or a schema migration history. [main.py:20](../../main.py#L20) · [root structure](03-structure.md#root); [database.py:25](../../vec_db/database.py#L25) · [Vec DB structure](03-structure.md#vec-db).

## Adding text

```mermaid
sequenceDiagram
    participant C as Client
    participant R as Vector route
    participant A as Authentication
    participant P as PostgreSQL
    participant E as Embedder
    participant D as VecDB
    participant S as VecStore
    participant H as HNSWIndex
    C->>R: POST /vec/add with text and bearer token
    R->>A: Resolve current user
    A->>P: Look up token subject
    P-->>A: User
    A-->>R: User
    R->>E: embed_text(text)
    E-->>R: Float vector
    R->>D: add(vector)
    D->>S: Write slot and count, then flush mapping
    S-->>D: Slot ID
    D->>H: Add vector with slot label, then save index
    D-->>R: Slot ID
    R->>P: Insert metadata and commit
    R-->>C: JSON id and success message
```

1. **Resolve input and dependencies.** FastAPI validates the `text` field, resolves the authenticated user and SQL session, and obtains the shared VecDB/embedder from app state. [vec.py:11](../../api/routers/vec.py#L11), [vec.py:23](../../api/routers/vec.py#L23) · [structure](03-structure.md#routers).
2. **Authenticate.** Decode the bearer token, require a username subject, and find that User in SQL. Invalid JWTs or missing users produce 401. [auth.py:34](../../api/auth.py#L34) · [structure](03-structure.md#api).
3. **Embed the text.** The selected provider either calls Gemini `embed_content` or hashes the entire input to seed a pseudo-random generator. Empty input returns an empty list for Gemini and a zero vector for the local provider. [embeddings.py:24](../../vec_db/embeddings.py#L24), [embeddings.py:49](../../vec_db/embeddings.py#L49) · [structure](03-structure.md#vec-db).
4. **Append to the vector file.** Check capacity and shape, write a float32 row at `n_vecs`, increment the count, write the header count at byte 12, and flush the mapping. Return the slot index. [vec_store.py:110](../../vec_db/storage/vec_store.py#L110) · [structure](03-structure.md#storage).
5. **Index and save.** VecDB adds the same vector under the slot label, then saves the graph to the final index path before returning. [vec_db.py:39](../../vec_db/storage/vec_db.py#L39), [hnsw_index.py:29](../../vec_db/storage/hnsw_index.py#L29), [hnsw_index.py:44](../../vec_db/storage/hnsw_index.py#L44) · [structure](03-structure.md#storage).
6. **Commit metadata and respond.** Insert the original text, user ID, and vector ID into SQL, commit, then return the ID and success message. A failure here leaves prior numerical writes without their SQL metadata; no compensation is implemented. [vec.py:35](../../api/routers/vec.py#L35) · [structure](03-structure.md#routers).

## Signup

```mermaid
flowchart LR
    C[JSON username and password] --> R[Signup handler]
    R --> Q{Username exists?}
    Q -->|yes| Bad[HTTP 400]
    Q -->|no| Hash[PBKDF2 password hash]
    Hash --> SQL[Insert User and commit]
    SQL --> OK[JSON success message]
```

1. **Accept signup JSON.** `UserSignup` requires username and password strings; the route checks for an existing username and responds with 400 if found. [user.py:11](../../api/routers/user.py#L11), [user.py:16](../../api/routers/user.py#L16) · [structure](03-structure.md#routers).
2. **Hash the password.** `get_password_hash` uses a Passlib context configured for PBKDF2-SHA256. [auth.py:16](../../api/auth.py#L16), [auth.py:23](../../api/auth.py#L23) · [structure](03-structure.md#api).
3. **Persist the account.** Add and commit a User, then return a success message. The model also declares username uniqueness; the route does not translate concurrent uniqueness violations. [user.py:23](../../api/routers/user.py#L23) · [router structure](03-structure.md#routers); [models.py:12](../../vec_db/models.py#L12) · [Vec DB structure](03-structure.md#vec-db).

## Login and bearer authentication

```mermaid
sequenceDiagram
    participant C as Client
    participant R as User route
    participant A as Auth helpers
    participant P as PostgreSQL
    C->>R: POST /user/login with form credentials
    R->>P: Find User by username
    P-->>R: User or no match
    R->>A: Verify password
    alt Missing user or invalid password
        R-->>C: HTTP 401
    else Valid credentials
        R->>A: Sign JWT with subject and expiry
        A-->>R: Token
        R-->>C: access_token and bearer token type
    end
    C->>A: Bearer token on protected request
    A->>P: Find decoded subject
    P-->>A: User or no match
    A-->>C: Dependency permits handler or returns 401
```

1. **Read OAuth2 form data.** Login uses form fields, unlike signup's JSON. Find the username and check its stored password hash; a missing user or mismatch returns 401. [user.py:31](../../api/routers/user.py#L31) · [structure](03-structure.md#routers).
2. **Issue a token.** Copy the subject data, add an expiration, sign with configured JWT settings, and return the token and bearer type. [auth.py:27](../../api/auth.py#L27) · [API structure](03-structure.md#api); [user.py:42](../../api/routers/user.py#L42) · [router structure](03-structure.md#routers).
3. **Resolve later protected requests.** `OAuth2PasswordBearer` extracts the token; `get_current_user` decodes it and queries SQL for its subject. This dependency does not authorize a particular vector ID. [auth.py:17](../../api/auth.py#L17), [auth.py:34](../../api/auth.py#L34) · [structure](03-structure.md#api).

## Similarity search

```mermaid
flowchart TD
    Req[Authenticated vec_id and k] --> Read[Read query vector by slot]
    Read --> Search[Global HNSW query for k plus 1]
    Search --> Trim[Remove self-match and take k]
    Trim --> SQL[Fetch caller-owned metadata for result IDs]
    SQL --> Join[Attach text when found]
    Join --> Result[Return every selected ID and distance]
```

1. **Validate the query slot and k.** The handler accepts `k` from 1 to 100 and translates an out-of-range vector ID to 404. It checks existence through the vector store, not ownership through SQL. [vec.py:77](../../api/routers/vec.py#L77) · [structure](03-structure.md#routers).
2. **Search the global graph.** Read the query vector again and call `VecDB.search` with `k + 1`. The wrapper converts to float32 and clamps neighbor count to its graph count before `knn_query`. No explicit empty-index branch exists. [vec.py:91](../../api/routers/vec.py#L91) · [router structure](03-structure.md#routers); [vec_db.py:54](../../vec_db/storage/vec_db.py#L54), [hnsw_index.py:38](../../vec_db/storage/hnsw_index.py#L38) · [storage structure](03-structure.md#storage).
3. **Remove self and enrich.** Exclude the query slot, take at most k results, then fetch matching metadata constrained to the caller's user ID. [vec.py:92](../../api/routers/vec.py#L92) · [structure](03-structure.md#routers).
4. **Return IDs, distances, and optional text.** Distances are rounded to six decimal places. Results without matching metadata remain in the response with null text, including another user's vector or a metadata-deleted vector. [vec.py:103](../../api/routers/vec.py#L103) · [structure](03-structure.md#routers).

## Exact distance

```mermaid
flowchart LR
    R[Authenticated id1 and id2] --> Get[Read both slots]
    Get --> Metric[Choose user metric or cosine]
    Metric --> Calc[Compute exact distance]
    Calc --> Out[JSON distance]
```

1. **Load two slots.** Retrieve both vectors from the shared VecDB and map an IndexError to 404. Authentication is required, but metadata ownership is not checked. [vec.py:59](../../api/routers/vec.py#L59) · [structure](03-structure.md#routers).
2. **Choose and calculate the metric.** Use the user's stored preference or cosine, convert arrays to lists, and calculate cosine distance, Euclidean distance, or negative dot product. Cosine returns zero if either norm makes the denominator zero. [vec.py:73](../../api/routers/vec.py#L73) · [router structure](03-structure.md#routers); [distance.py:14](../../vec_db/distance.py#L14) · [Vec DB structure](03-structure.md#vec-db).
3. **Return the scalar.** The handler returns a `distance` field. This metric choice does not reconfigure the HNSW similarity index. [vec.py:75](../../api/routers/vec.py#L75) · [router structure](03-structure.md#routers); [vec_db.py:19](../../vec_db/storage/vec_db.py#L19) · [storage structure](03-structure.md#storage).

## Deleting metadata

```mermaid
flowchart LR
    R[Authenticated delete by vector ID] --> Find{Caller-owned metadata exists?}
    Find -->|no| Bad[HTTP 404]
    Find -->|yes| SQL[Delete first matching row and commit]
    SQL --> OK[JSON success; numerical stores unchanged]
```

1. **Find an owned row.** Query Metadata using both vector ID and current user ID, taking the first match. Return 404 if absent. [vec.py:41](../../api/routers/vec.py#L41) · [structure](03-structure.md#routers).
2. **Delete and commit SQL only.** The handler has no VecDB dependency and makes no vector-file or graph mutation. Return a success message after the SQL commit; the numerical slot remains readable/searchable. [vec.py:55](../../api/routers/vec.py#L55) · [structure](03-structure.md#routers).

## Shutdown

```mermaid
flowchart LR
    Life[Lifespan resumes after yield] --> DB[VecDB.close]
    DB --> Flush[Flush mapped file]
    Flush --> Close[Close mapping and file handle]
```

1. **Leave lifespan.** Normal shutdown calls `vec_db.close()` after the lifespan yield. [main.py:20](../../main.py#L20) · [structure](03-structure.md#root).
2. **Close vector resources.** VecDB delegates to VecStore, which uses a closed flag, flushes/closes the mapping, and closes the file handle. Destructors also call close. No final index save or explicit SQL-session/engine cleanup is included in this path. [vec_db.py:66](../../vec_db/storage/vec_db.py#L66), [vec_store.py:144](../../vec_db/storage/vec_store.py#L144) · [structure](03-structure.md#storage).

## Build and CI

```mermaid
flowchart TD
    Event[Push or pull request] --> Lint[Install uv and Python 3.12]
    Lint --> Sync[Sync all dependency groups]
    Sync --> Check[Pylint tracked Python files]
    Push[Push to main or version tag] --> Hub[Docker Hub login and image tags]
    Hub --> Build[Buildx amd64 build]
    Build --> Builder[Python builder with C++ tools and uv sync]
    Builder --> Runtime[Copy environment into non-root runtime image]
    Runtime --> Publish[Push tagged image to Docker Hub]
```

1. **Install and lint.** Push/PR CI installs uv and Python 3.12, synchronizes all dependency groups, and lints tracked Python files. This workflow does not execute storage tests. [pylint.yml:3](../../.github/workflows/pylint.yml#L3), [pylint.yml:17](../../.github/workflows/pylint.yml#L17) · [structure](03-structure.md#workflows).
2. **Prepare image publication.** Main-branch and version-tag pushes trigger checkout, Buildx setup, Docker Hub authentication, and tag extraction. Secret names are referenced by the workflow; no secret values belong in this guide. [docker-publish.yml:3](../../.github/workflows/docker-publish.yml#L3), [docker-publish.yml:18](../../.github/workflows/docker-publish.yml#L18) · [structure](03-structure.md#workflows).
3. **Build the environment.** The builder installs C++ tools, copies uv from its latest image, synchronizes frozen production dependencies, copies source, and synchronizes again. [Dockerfile:6](../../Dockerfile#L6) · [structure](03-structure.md#root).
4. **Assemble runtime.** Copy the environment/source into a Python 3.12 image, install libstdc++, create a non-root user and data directory, expose port 8000, and configure the `/docs` health check plus Uvicorn command. [Dockerfile:40](../../Dockerfile#L40) · [structure](03-structure.md#root).
5. **Publish, not deploy.** Buildx pushes a `linux/amd64` image with GitHub Actions cache settings. No subsequent service rollout is declared. [docker-publish.yml:43](../../.github/workflows/docker-publish.yml#L43) · [structure](03-structure.md#workflows).

There are no scheduled application jobs in the inspected entry point: initialization, request handling, and shutdown are the defined lifecycle. The [gotchas](05-decisions.md#gotchas) explain why these flows should not be read as established durability or isolation guarantees.
