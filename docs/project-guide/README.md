[All documentation](../README.md)

# Inside Slate Vec DB

The shortest route through the code is a single question. How does
`drinks.query([6, 7], k=1, where={"iced": True})` return `lemonade`?

First the collection looks up which records qualify. The engine reads
those vectors and ranks them by distance. The collection turns the winning
row number back into a drink name. The chapters below build each part of
that explanation from a runnable example.

## Reading path

| Chapter | Question | Try it |
| --- | --- | --- |
| [0. First search](00-first-search.md) | What do the numbers mean? | Change the cutoff and predict the answer. |
| [1. Architecture](01-architecture.md) | Where do the name, ratings and filter live? | Match the three records to their physical slots. |
| [2. Record lifecycle](02-flow.md) | How can an ID survive a replacement or restart? | Measure live records and free slots before and after compaction. |
| [3. Source map](03-structure.md) | Which function makes each decision? | Follow one query and run the tests that protect it. |
| [4. Technology](04-tech-stack.md) | Where do text vectors come from? How do the bytes get read? | Encode a tiny corpus locally and search it. |
| [5. Search tradeoffs](05-decisions.md) | When can an index give the wrong neighbor? | Reproduce two misses and recover the exact winner. |

Run the examples from the repository root after [setup](../README.md#set-up-once).
Each example creates its own data. There is no need to keep a Python session
open as you move between chapters.

## After the tour

- **Build a Python application.** Start with [collections](../collections.md),
  then choose a [metric and search method](../search.md).
- **Build a client.** Follow the [authenticated HTTP demo](../api-demo.md).
  The service has its own numeric IDs and owner checks.
- **Maintain a store.** Read [storage and recovery](../storage.md) before
  [backup and restore](../operations.md#offline-backup-and-restore).
- **Evaluate a change.** Run the [small benchmark](../benchmarks.md)
  and inspect [paging behavior](../paging.md) before scaling up.

The [historical notes](../archive/README.md) describe the earlier prototype.
