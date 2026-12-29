# Operating the HTTP service

Run one Linux worker per data directory on a local filesystem. Open the
database after forking. Use the [local HTTP example](api-demo.md) to try the
service with disposable data. For PostgreSQL, configure the environment
before starting the server.

Start from the project root. Exported variables override settings in the
local `.env` file. Replace the example credentials before starting the service.

```env
DB_URI=postgresql://user:password@localhost:5432/mydb
EMBEDDING_PROVIDER=gemini
GOOGLE_API_KEY=your_google_api_key
SECRET_KEY=
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=30
VEC_DB_PATH=./data
```

The service requires a private `SECRET_KEY` of at least 32 bytes.
Generate it once with `python -c "import secrets; print(secrets.token_hex(32))"`.
Tokens expire after 30 minutes by default.

Run `make dev` for local development on `127.0.0.1:8000`.
`make start` binds to all interfaces. The service creates missing tables at
startup. `make init` initializes SQL tables separately. The `make clean`
and `make migrate` targets delete local data and reset the metadata schema,
respectively. Keep durable data outside the checkout.

## Embedding compatibility

Use `EMBEDDING_PROVIDER=demo` for offline tests only. Its repeatable hash vectors
have no semantic meaning. The service binds each directory to its provider,
model, dimension and normalization at open. Keep the provider fixed for the
process lifetime. For an unknown legacy collection or a model change, back up
both stores and re-embed the original text into a new directory with a matching
fresh metadata database. Never relabel existing vectors.

## Service dataset pairing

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

## Existing PostgreSQL metadata

Each service database maps a global vector ID to exactly one owner. For an
existing schema, back up the database, stop writers and run
`uv run python -m vec_db.index_metadata` during a maintenance window. It locks
writes, checks for duplicate IDs and creates the unique ID and owner lookup
indexes in a transaction. A duplicate aborts the upgrade without deleting rows.
Existing indexes must match the required uniqueness, key order and full
table coverage. Repair any conflicting definition offline before retrying.
Resolve ownership against the backup before retrying. Fresh schemas include both
indexes. The destructive `make migrate` target is unrelated.

## Commit and retry policy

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

## Service readiness and write failures

`GET /ready` checks the writer and SQL binding with a one-second response
deadline. A closed engine or an unavailable database returns 503. Restore
storage and restart the worker to recover a closed writer. Docker uses this
endpoint. Invalid input returns 422. A 507 capacity error occurs before
commit. A 507 disk error or 503 storage failure can follow a committed write.
Check the outcome before retrying to avoid duplicates.

## Service growth

New stores default to VEC_DB_CAPACITY=100000 and VEC_DB_GROW=false.
Set capacity to a positive integer up to 2147483647 before creation.
For a fixed v2 store, stop the writer, back up SQL and data, then restart with
VEC_DB_GROW=true. The existing primary sets the segment width. The manifest
keeps growth enabled on subsequent opens. Do not remove it. Budget roughly
width × (4 × dimension + 4) bytes per new segment, plus the WAL, graph
snapshot and a growing in-memory HNSW index. Allow extra RAM during rebuilds.
Deletion never frees physical slots. Check store.capacity_info() for live
rows and remaining provisioned slots. Fixed exhaustion returns 507.

## Offline backup and restore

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
Vectors and collection files are plaintext. Use checksums to detect accidental
damage. Restore only trusted backups. SQL commit
and directory rename cannot be atomic together. After an interrupted restore
use new empty targets. Verify readiness and sample queries before cutover.

## Publishing

To publish a reviewed release, run Docker Publish from Actions on main once
(`gh workflow run docker-publish.yml --ref main`). Ordinary pushes run CI only.
Publication reruns both checks at the selected commit, pushes the full SHA
tag, and promotes its digest to main and latest only while that commit is
current. Retries reuse existing SHA tags. Push a vX.Y.Z tag for an explicit
X.Y.Z image without moving latest. PR checks receive no registry credentials.

The Docker Hub image retains its existing `cool-vec` name. The repository
rename does not change existing container references.
