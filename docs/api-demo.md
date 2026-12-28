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
