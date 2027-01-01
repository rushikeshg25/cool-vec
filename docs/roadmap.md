[Docs](README.md) / [Project guide](project-guide/README.md)

# Slate Vec DB roadmap

The experiments below are open questions. The middle column links to the
behavior you can use today. Start with a measurement so you can check
whether a future change helps.

| Question | What exists now | How to investigate |
| --- | --- | --- |
| When is it worth indexing a metadata field? | [Optional equality indexes](collections.md#metadata-indexes) narrow the rows that need JSON checks. | Run the same query before and after indexing. Vary the share of matching records. Count candidates, SQL statements and time including JSON decoding. Check that results agree. |
| When does a filtered graph outperform a scan? | The [filtered HNSW path](search.md#hnsw) can switch to exact scoring. | Vary how many rows each owner has. Compare with exact search for the same owner. Track recall, incomplete results, slow queries and memory for the allowed IDs. |
| How long do maintenance operations interrupt reads? | [Checkpoints](storage.md#write-ahead-recovery) need exclusive access. [Compaction](collections.md#reclaim-deleted-slots) requires a closed collection. | Measure reader wait time during a checkpoint and the separate offline window for compaction. Include the extra space required during the copy. |
| Can old retry receipts expire safely? | [Insert receipts](operations.md#commit-and-retry-policy) last for the account lifetime. | Define the promised retry window first. Test delayed, repeated and conflicting requests on either side of that boundary. |

See [benchmarks](benchmarks.md) for the existing experiments and
[the original proposal](archive/roadmap.md) for historical context.
