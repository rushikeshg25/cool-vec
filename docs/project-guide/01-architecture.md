[Docs](../README.md) / [Project guide](README.md)

# 1. How the pieces fit together

A named collection answers two questions. **Which records may I consider?**
The collection uses IDs and metadata to decide. **Which of those records
are closest?** The vector engine compares the numbers.

## One drink, two lookups

In the [first search](00-first-search.md), you inserted tea, lemonade and
cider into an empty collection. A **slot** is the position of a vector
inside the engine. Slot numbers start at zero.

| Public ID | Metadata in SQLite | Slot | Numbers in the vector file |
| --- | --- | ---: | --- |
| `"tea"` | `{"iced": true}` | 0 | `[2, 1]` |
| `"lemonade"` | `{"iced": true}` | 1 | `[6, 8]` |
| `"cider"` | `{"iced": false}` | 2 | `[6, 7]` |

SQLite stores the first three columns together in a local database file.
The last column has a fixed size for every record. Given a slot, the engine
can calculate the location of the vector directly.

- `drinks.get("lemonade")` looks up slot 1, then reads its numbers.
- `drinks.query([6, 7], k=1, where={"iced": True})` starts with slots
  0 and 1. The engine returns slot 1 at distance 1. The collection looks
  up the public ID for that slot.

Keep the public ID in your application. Replacement and compaction can
move the numbers to another slot. The public ID still refers to the drink.

## The dense engine

A **dense** vector supplies a number for every dimension, even when that
number is zero. [VecDB](../../vec_db/storage/vec_db.py) coordinates the
following parts for dense vectors.

```mermaid
flowchart TD
    P[Python application] --> C[Catalog and Collection]
    C --> R[SQLite records and attributes]
    C --> V[VecDB]
    S[HTTP client] --> A[FastAPI routes]
    A --> M[Service SQL accounts and text]
    A --> E[Text encoder]
    E --> A
    A --> V
    V --> W[Write-ahead log]
    V --> F[Original float32 rows]
    V --> I[HNSW graph and optional IVF or PQ indexes]
```

The diagram shows shared **code**. Give an embedded collection and an
HTTP service separate data directories. Each has its own rules for deciding
which rows are visible.

| Part | Why it exists | What happens if the process stops? |
| --- | --- | --- |
| Original rows | Supply the values for reads and exact scores. | The files stay on disk. Opening checks the stored rows. |
| Write-ahead log (WAL) | Records changes before the engine applies them to the row file. | Opening can finish committed changes from the log. |
| Mapping | Connects a slot to a public ID or an HTTP account and text. | Opening checks that the mappings agree with the engine. |
| Search index | Organizes rows so a search can inspect fewer originals. | A matching saved index can load again. The engine can rebuild stale indexes. |

An exact query can read the rows directly. The engine still maintains a
graph for approximate search. The first IVF-Flat or PQ query can also train
a separate index. [Chapter 5](05-decisions.md) explains each shortcut.

## Which interface do you need?

| Start here | What you supply | What identifies a result |
| --- | --- | --- |
| [Catalog](../../vec_db/catalog.py) in Python | A trusted owner, collection name, vectors and optional JSON metadata | An integer or string ID within one collection |
| [VecDB](../../vec_db/storage/vec_db.py) in Python | A private directory, matching dimensions and numeric vectors | A physical slot. Raw replacement returns a new one. |
| [HTTP service](../api-demo.md) | A login, text for dense inserts and text or a compatible vector for queries | A numeric vector ID. The service checks the caller's ownership. |
| [BinaryDB](../search.md#binary-vectors) in Python | Fixed-width lists of bits in a separate directory | A numeric ID in a local SQLite database |

**Embedded** means Python opens the database in your process. Your application
must decide which owner to pass to `Catalog`. Supplying an owner string
selects a directory. It does not authenticate a person.

The HTTP service uses its own SQL tables for users, text and ownership.
Its binary routes also store packed bits in SQL. They bypass the dense
engine. The [interactive demos](../playground.md) use temporary data and
work independently of the authenticated service.

## Check your understanding

Suppose the only file you kept was `vectors.bin`. Could you still tell
which drinks were iced? The file holds ratings and integrity information.
The iced flags and names live in `records.db`. Even the deletion history
depends on other files. Keep a [complete backup](../operations.md#offline-backup-and-restore).

[Previous · First search](00-first-search.md) · [Next · Follow one record](02-flow.md)
