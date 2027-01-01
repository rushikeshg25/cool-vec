[Docs](../README.md) / [Project guide](README.md)

# 2. Follow one record from insert to restart

**A vector can be on disk before it has a name.** The engine makes the
numbers durable. The collection then commits the mapping that makes the
record visible. Understanding these two steps explains what Slate can
recover after a crash.

## Insert lemonade

Start with tea in slot 0. Your application calls
`drinks.add([6, 8], record_id="lemonade", metadata={"iced": True})`.

1. [Collection.add](../../vec_db/records.py) starts a SQLite transaction.
   It reserves the key and attributes. A transaction lets SQLite accept or
   undo those edits as a group. A duplicate key fails here.
2. [VecDB._append](../../vec_db/storage/vec_db.py) checks the length and
   values, takes a float32 copy and reserves space for slot 1.
3. [Journal.append_group](../../vec_db/storage/wal.py) writes a numbered
   entry with a checksum to a redo log. It asks the filesystem to sync
   those bytes, then publishes the committed end of the log in `wal.json`.
   From this point, recovery can finish the vector write.
4. [VecStore](../../vec_db/storage/vec_store.py) writes the numbers and
   checksum and updates the row count. VecDB adds slot 1 to the graph.
5. The collection sets the reserved key's slot to 1 and commits SQLite.
   `add` returns `"lemonade"`. Other operations on the collection can now
   see the completed mapping.

A [batch](../collections.md#batch-writes) reserves its keys first and
publishes one log boundary for the whole group. The mapping still has a
separate commit.

## Search the collection

After adding cider, run the iced query from [chapter 0](00-first-search.md).
The call follows this path even when a graph is available.

```text
query [6, 7], k=1, where={"iced": True}
   │
   ├─ SQLite and JSON checks       eligible slots 0, 1
   ├─ exact score of original rows slot 0 → √52, slot 1 → 1
   ├─ keep the best k              slot 1 → 1
   ├─ apply max_distance if set    keep scores at or below the limit
   └─ translate slot to public ID  [{"id": "lemonade", "distance": 1.0}]
```

The exact scan works in blocks of 512 rows by default. After each block
it keeps the best `k` scores so far. A discarded score already has at least
`k` better choices, including the slot-number rule for ties. Reading more
rows cannot bring it back into the top `k`.

## Watch records move

What happens to the free space if you replace lemonade and delete tea?
Run this independent example after [setup](../README.md#set-up-once).

```sh
uv run --frozen python - <<'PY'
from tempfile import TemporaryDirectory
from vec_db import Catalog

def report(label, drinks):
    state = drinks.engine.stats()
    print(label, state["live"], state["remaining"], state["deleted"])

with TemporaryDirectory() as root:
    catalog = Catalog(root, owner="demo")
    with catalog.create("drinks", dim=2, space="l2", capacity=8) as drinks:
        drinks.add_batch([
            {"record_id": "tea", "vector": [2, 1]},
            {"record_id": "lemonade", "vector": [6, 8], "metadata": {"iced": True}},
            {"record_id": "cider", "vector": [6, 7]},
        ])
        report("insert", drinks)
        drinks.replace("lemonade", [6, 9])
        report("replace", drinks)
        drinks.delete("tea")
        report("delete", drinks)

    with catalog.open("drinks") as drinks:
        report("reopen", drinks)
        print(drinks.get_batch(["tea", "lemonade"]))

    catalog.compact("drinks")
    with catalog.open("drinks") as drinks:
        report("compact", drinks)
        print(drinks.get("lemonade").tolist())
PY
```

Read the numeric columns as **live records**, **unused slots** and
**deleted slots**, in that order.

```text
insert 3 5 0
replace 3 4 1
delete 2 4 2
reopen 2 4 2
[None, {'id': 'lemonade', 'metadata': {'iced': True}}]
compact 2 6 0
[6.0, 9.0]
```

- **Replace** appends slot 3, moves the lemonade mapping to it and then
  retires slot 1. The public ID and metadata survive.
- **Delete** clears the tea mapping and retires slot 0. The database
  remembers the deletion with a marker called a **tombstone**. The key
  stays reserved. The old bytes can still occupy disk space.
- **Reopen** checks the stored rows, replays committed changes and reconciles
  mappings. The unused slot count stays at four.
- **Compact** copies the two live records into a new set of files, called a
  generation. It checks that generation and switches `current.json` to it.
  Close the collection before compacting. Allow space for both copies.

## What if a write stops halfway?

| Last completed step of a new insert | What opening the named collection does |
| --- | --- |
| Log bytes written, boundary still unchanged | Recovery ignores the uncommitted tail. SQLite rolls back the unfinished key reservation. |
| Log boundary published, mapping uncommitted | Recovery can finish the row. Reconciliation hides the unmapped slot in **quarantine**. It cannot appear in a result. |
| Mapping committed, reply lost | The record can already be visible. Look up its public ID before retrying. |
| Committed log or primary row fails verification | Opening stops. Preserve the files and restore a verified backup. |

A **checkpoint** saves the graph and deletion state and advances the log
base. It reduces the log work left for a future open. A checkpoint leaves
slot positions alone. Compaction rewrites them. Closing an embedded handle
releases the lock without forcing a checkpoint.

The HTTP service has a similar gap between the engine write and its own
SQL commit. Use an [idempotency key](../operations.md#commit-and-retry-policy)
to identify retries. A raw `VecDB` has no mapping step. Its committed log
already determines which changes survive.

[Previous · Architecture](01-architecture.md) · [Next · Find the code and tests](03-structure.md)
