> Historical proposal. Use the [v2 guide](../storage.md) for recovery.

# Vector Database Roadmap

Proposed improvements, roughly in priority order, toward a reliable single-process vector database. This document is a plan; listed capabilities are not claims about the current implementation.

1. **Reproducible setup:** Declare missing dependencies, fix startup/configuration handling, and replace `/tmp` test references with tests committed to the repository.

2. **Standalone engine:** Make the storage engine usable without FastAPI, PostgreSQL, or an embedding provider. Keep HTTP and embedding generation outside the core.

3. **Collections:** Separate datasets with their own dimensions, distance metric, embedding configuration, and index settings.

4. **Stable record IDs:** Separate public IDs from physical file offsets. Support caller-provided IDs and define duplicate-ID behavior.

5. **Complete record model:** Store vectors, metadata, versions, and deletion state under one consistent ownership and recovery model.

6. **Input validation:** Reject wrong dimensions, NaN/infinite values, invalid query parameters, and oversized payloads. Define zero-vector behavior.

7. **Consistent distance semantics:** Make exact search, approximate search, and distance endpoints agree on metrics, normalization, score direction, and squared versus ordinary Euclidean distance.

8. **Full record operations:** Support insert, upsert, get, batch get, metadata update, delete, and paginated record listing.

9. **Real deletion:** Persist tombstones, exclude deleted records from all reads and searches, and eventually reclaim their storage.

10. **Tenant isolation:** Enforce ownership before reading or searching vectors. Prevent other users' IDs, distances, and metadata from appearing.

11. **Useful search interface:** Accept arbitrary query vectors and optionally text queries. Support top-k, metadata filters, score thresholds, and configurable result fields.

12. **Exact search baseline:** Implement brute-force search over live, eligible records for small datasets, filtered queries, and correctness comparisons.

13. **Explicit write guarantees:** Define when a write is durable and visible, whether batches are atomic, and what happens when clients retry after a timeout.

14. **Write-ahead logging:** Durably record mutations before acknowledging them, with sequence numbers, checksums, and safe handling of incomplete trailing writes.

15. **Crash recovery:** Replay committed mutations, recover deletions and updates, detect corrupt state, and rebuild missing or stale indexes.

16. **Safe checkpoints:** Save consistent snapshots, publish them atomically, track their log position, and discard old log entries only when recovery remains safe.

17. **Concurrency control:** Serialize mutations initially, coordinate searches with index updates, enforce process ownership of database files, and close resources reliably.

18. **Batch ingestion:** Validate and insert batches efficiently, amortize disk synchronization, and stop saving the entire HNSW index after every insertion.

19. **Index lifecycle:** Support initial builds, reloads, rebuilds, capacity growth, update/delete handling, and restoration of query settings.

20. **Filtered nearest-neighbor search:** Choose between exact search over eligible records and filtered approximate search. Avoid simply filtering a global top-k, which can underfill results and miss relevant neighbors.

21. **Storage growth and compaction:** Grow beyond fixed capacity, reclaim obsolete records, and preserve stable IDs during physical reorganization.

22. **File-format integrity:** Validate headers and file lengths, detect corruption, version persisted formats, and provide explicit migration behavior.

23. **Embedding consistency:** Record model/version/dimensions, prevent incompatible embeddings from mixing, and make the random hash embedder explicitly a test fixture.

24. **Correctness tests:** Cover empty collections, invalid vectors, duplicate IDs, updates, deletes, filtering, isolation, and restart behavior.

25. **Failure tests:** Inject failures between write stages; test abrupt termination, disk-full conditions, truncated logs, corrupt snapshots, and failed index saves.

26. **Search benchmarks:** Measure recall@k against exact search, latency percentiles, ingestion throughput, memory usage, disk usage, and startup/recovery time.

27. **Operational visibility:** Expose live/deleted counts, index progress, checkpoint age, disk usage, request timings, and actionable errors.

28. **Backup and restore:** Produce consistent backups and verify restoration into a clean database.

29. **Service hardening:** Bound request sizes and concurrency, clean up database sessions, handle overload, shut down gracefully, and document supported deployment modes.

30. **Documentation and tooling:** Provide a working quickstart, Python usage examples, API examples, benchmark commands, and clear durability/concurrency guarantees.

31. **Optional deeper work:** Implement HNSW yourself, experiment with alternative indexes or quantization, and investigate replication or sharding only after measurements justify them.
