[Docs](README.md) / [How the service fits](project-guide/01-architecture.md)

# Authenticated HTTP demo

Send text to the service, search it and delete it. The service converts
text into a vector, saves the numbers in the engine and stores the text and
owner in SQL. A query searches the signed-in user's eligible records.

This example uses disposable SQLite and vector files on your own computer.
The `demo` encoder gives identical text identical numbers. It has no language
understanding. Use [Orbit](playground.md#try-orbit) to explore word overlap.
Complete [setup](README.md#set-up-once) first.

## Run the example as a test

```sh
uv run --frozen python -m pytest -q tests/test_api_example.py
```

Expect one passing test. The [test](../tests/test_api_example.py) runs the
FastAPI startup and shutdown code in process. It needs no listening port.

## Start a disposable server

In terminal 1, use the repository root. Leave this command running while you
try **either** the curl walkthrough **or** Postman. Each assumes a fresh
database. Press Ctrl+C to stop the server. On normal exit Python removes
the test directory.

```sh
uv run --frozen python - <<'PY'
import os
import secrets
from tempfile import TemporaryDirectory
import uvicorn

with TemporaryDirectory() as root:
    os.environ.update(
        DB_URI=f"sqlite:///{root}/demo.db",
        VEC_DB_PATH=f"{root}/data",
        VEC_DB_CAPACITY="32",
        VEC_DB_GROW="false",
        EMBEDDING_PROVIDER="demo",
        GOOGLE_API_KEY="",
        SECRET_KEY=secrets.token_hex(32),
        ALGORITHM="HS256",
        ACCESS_TOKEN_EXPIRE_MINUTES="30",
    )
    uvicorn.run("main:app", host="127.0.0.1", port=8000)
PY
```

## Sign up and log in

In terminal 2, open the same repository root. Use these sample credentials
only with the disposable server. Signup takes JSON. Login takes form fields
and returns a temporary **bearer token** that identifies your account.
Keep this terminal open for the remaining commands.

```sh
base=http://127.0.0.1:8000
curl -fsS "$base/ready"
curl -fsS "$base/user/signup" -H 'Content-Type: application/json' \
  -d '{"username":"taste-test","password":"local-example-only"}'
token=$(curl -fsS "$base/user/login" \
  -d 'username=taste-test&password=local-example-only' |
  uv run --frozen python -c 'import json, sys; print(json.load(sys.stdin)["access_token"])')
```

Expect `{"ready":true}` and a user creation message. The shell saves the
token in `token`. If login fails, fix that before continuing.

## Adding a Vector

```sh
curl -fsS "$base/vec/add" -H "Authorization: Bearer $token" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: tea-1' \
  -d '{"text":"iced tea"}'
curl -fsS "$base/vec/batch" -H "Authorization: Bearer $token" \
  -H 'Content-Type: application/json' -H 'Idempotency-Key: drinks-1' \
  -d '{"items":[{"text":"iced lemonade"},{"text":"warm cider"}]}'
```

On an empty store, the first response includes `"id":0`. The second
returns `{"ids":[1,2]}`. Repeat these requests with the same keys and
bodies to get the saved responses without creating duplicates. Changing
the text with the same key returns HTTP 409.

## Query without inserting

```sh
curl -fsS "$base/vec/query" -H "Authorization: Bearer $token" \
  -H 'Content-Type: application/json' \
  -d '{"text":"iced tea","text_prefix":"iced","k":2,"max_distance":0}'
```

```json
[{"id":0,"distance":0.0,"text":"iced tea"}]
```

The prefix keeps the two iced drinks. The cutoff keeps only zero distance.
Remove `"max_distance":0` and the preceding comma to see both. A query
leaves the stored record count unchanged.

Supply exactly one of `text` and `vector`. A raw vector must have 3,072
components in the current encoder's space. The optional `ids` list and
literal `text_prefix` constrain eligibility before ranking. `max_distance`
uses the unrounded score and includes equality. Use `"fields":["id","text"]`
to omit scores from the response.

Send `k` as a JSON integer from 1 to 100. The default strategy is `exact`.
For approximate search use `"strategy":"hnsw"`, `"strategy":"ivf_flat"`
with optional `nprobe`, or `"strategy":"pq"` with optional `rerank`.
See [compatible metrics](search.md) before combining options.

## Similarity Search

```sh
curl -fsS -X POST "$base/vec/similarity?vec_id=0&k=2" \
  -H "Authorization: Bearer $token"
curl -fsS -X POST "$base/vec/distance?id1=0&id2=1" \
  -H "Authorization: Bearer $token"
```

Similarity uses a stored vector as the query and excludes that ID.
Expect IDs 1 and 2. Distance returns one score for the requested pair.
The similarity response rounds distances to six decimal places.

## Delete and verify

```sh
curl -fsS -X DELETE "$base/vec/0" -H "Authorization: Bearer $token"
curl -fsS "$base/vec/query" -H "Authorization: Bearer $token" \
  -H 'Content-Type: application/json' -d '{"text":"iced tea","ids":[0]}'
unset token
```

The last query returns `[]`. Stop the server in terminal 1.

## Use Postman

Start the disposable server again for a fresh dataset. Import
[the collection](postman_collection.json) and run the requests in order.
Login saves the token. The collection inserts `ice`, `blue ice` and `lava`.
The prefix filter isolates ID 1. The raw query uses a 3,072-component
unit vector. The final request deletes ID 0.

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
