# Slate Vec DB roadmap

The [project tour](project-guide/README.md) covers shipped features.
See [storage and recovery](storage.md) for operations and
[the original proposal](archive/roadmap.md) for historical context.

## Next experiments

- Measure attribute indexes for selective JSON filters. Track matching rows,
  SQL statements and total time including decoding.
- Compare owner-filtered HNSW with exact scans on larger, skewed collections.
  Track recall, underfilled results, tail latency and eligible-set memory.
- Measure reader stalls during checkpoint and compaction before changing
  single-writer synchronization.
- Evaluate bounded receipt pruning with a documented retry window. Current
  receipts are retained for the account lifetime.
