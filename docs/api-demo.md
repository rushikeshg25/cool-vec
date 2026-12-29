# Authenticated HTTP demo

From the repository root, run the example against fresh temporary storage.

```sh
uv run --frozen python -m pytest -q tests/test_api_example.py
```

The [executable example](../tests/test_api_example.py) starts the actual
FastAPI lifespan in process. For Postman use a fresh demo service on loopback
and import [the collection](postman_collection.json). This shell session
contains only local test settings.

```sh
demo=$(mktemp -d)
export DB_URI="sqlite:///$demo/demo.db" VEC_DB_PATH="$demo/data"
export VEC_DB_CAPACITY=32 EMBEDDING_PROVIDER=demo GOOGLE_API_KEY=''
export SECRET_KEY="$(uv run --frozen python -c 'import secrets; print(secrets.token_hex(32))')"
uv run --frozen uvicorn main:app --host 127.0.0.1 --port 8000
```

Run requests in order on an empty database. Login saves the token for
subsequent requests. Insert ID 0 and batch IDs 1 and 2. Similarity excludes
the reference. The prefix filter narrows matches to ID 1. The raw query
uses a unit vector with 3072 components. The last request deletes ID 0.
The service demo vectors have no semantic meaning. For word overlap use Orbit.

## Endpoints

Open [the interactive API reference](http://127.0.0.1:8000/docs) while the
service is running. Sign up with a JSON username and password, then log in
using form data. Send the returned bearer token with all vector requests.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/ready` | Check storage and SQL readiness. |
| POST | `/user/signup`, `/user/login` | Create an account and obtain a token. |
| POST | `/vec/add`, `/vec/batch` | Embed text and store one item or a batch. |
| POST | `/vec/query` | Search using text or a raw vector without adding a record. |
| POST | `/vec/similarity` | Supply `vec_id` and `k` as query parameters. The reference row is excluded. |
| POST | `/vec/distance` | Compare stored rows `id1` and `id2`. |
| DELETE | `/vec/{vec_id}` | Delete an owned record. Repeating the request returns 404. |
| POST | `/vec/binary`, `/vec/binary/query` | Store or search [packed bits](search.md#binary-vectors). |
| GET, DELETE | `/vec/binary/{id}` | Read or delete one owned binary record. |

Text must include a non-space character and fit within 32,768 characters.
See the [service guide](operations.md#commit-and-retry-policy) for retry
semantics and idempotency keys.

## Adding a Vector
```bash
curl -X POST "http://127.0.0.1:8000/vec/add" \
     -H "Authorization: Bearer <your_token>" \
     -H "Content-Type: application/json" \
     -d '{"text": "The quick brown fox jumps over the lazy dog."}'
```

## Similarity Search
```bash
curl -X POST "http://127.0.0.1:8000/vec/similarity?vec_id=0&k=3" \
     -H "Authorization: Bearer <your_token>"
```

## Query without inserting

Authenticated `POST /vec/query` accepts either `text` or a raw `vector` in the
configured embedding space. This example searches for tea.

```json
{"text":"tea","k":5,"text_prefix":"Recipe","max_distance":0.5,"fields":["id","text"]}
```

The optional `ids` filter and literal text prefix restrict the caller's eligible
records before exact scoring. Lower distances rank first. The inclusive cutoff
uses unrounded scores. Existing `/vec/similarity` still accepts a stored ID.

Send `k` as a JSON integer from 1 to 100. Supported strategies are `exact`
(the default), `hnsw`, `ivf_flat` and `pq`. See [search and scoring](search.md)
for compatible metrics and examples.
