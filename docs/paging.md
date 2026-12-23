# Read behavior under a 128 MiB limit

Build the current checkout and run the three workloads in separate Linux containers.
The image needs no service configuration for these commands.

```bash
docker build -t cool-vec:paging .
for block in 1 64; do
  docker run --rm --network none --memory=128m --memory-swap=128m --cpus=2 \
    -e OPENBLAS_NUM_THREADS=1 cool-vec:paging python -m experiments.paging \
    store --rows 80000 --block "$block"
done
docker run --rm --network none --memory=128m --memory-swap=128m --cpus=2 \
  -e OPENBLAS_NUM_THREADS=1 cool-vec:paging python -m experiments.paging graph --rows 8192
```

The mapped fixture contains 80,000 rows of 512 float32 values (156.25 MiB
before headers and checksums). The smaller, resident HNSW fixture uses L2 so
reading a label returns the original values. The graph test isolates vector
retrieval through the native index. It does not time nearest-neighbor traversal.

Each pattern runs 128 requests of 64 IDs in the order shown. Sequential IDs
are contiguous. Random IDs use a fixed seed. Filtered IDs select every thirteenth
row and wrap. Every returned component is checked against an independent
regeneration outside the timed region. The runs share the OS page cache within
each process. These are local observations, not cold-cache guarantees.

| Reader | Pattern | p99 per request (µs) | Minor faults | Major faults | RSS (KiB) |
| --- | --- | ---: | ---: | ---: | ---: |
| Single reads | Sequential | 326 | 160 | 9 | 91,136 |
| Single reads | Random | 8,916 | 1,424 | 3,406 | 67,496 |
| Single reads | Filtered | 5,410 | 2,136 | 2,149 | 85,708 |
| Block of 64 | Sequential | 270 | 167 | 9 | 90,880 |
| Block of 64 | Random | 8,320 | 1,424 | 3,422 | 67,068 |
| Block of 64 | Filtered | 5,250 | 2,073 | 2,166 | 84,972 |
| Native graph | Sequential | 1,239 | 544 | 0 | 76,240 |
| Native graph | Random | 1,129 | 20 | 0 | 76,320 |
| Native graph | Filtered | 1,056 | 0 | 0 | 76,320 |

Store RSS measures mapped file pages after each pattern. Graph RSS covers
the whole process, including Python. The JSON also reports process RSS for
store runs. Linux process RSS can include shared pages charged elsewhere.
The cgroup reported a 134,217,728 byte limit in all three runs.

Use bounded 64-row gathers for a multi-ID request. They lowered measured
tail latency in all three store workloads, but random reads still had thousands
of major faults. Keep OS paging and measure locality on real workloads before
adding a second cache. At this dimension a 64-row result owns 128 KiB.
Single and batch reads return independent arrays safe after close. Internal
mapping views must stay inside the storage lock and end before close.
