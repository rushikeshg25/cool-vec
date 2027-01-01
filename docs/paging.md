[Docs](README.md) / [Storage](storage.md) / [Benchmarks](benchmarks.md)

# Read behavior under a 128 MiB limit

**Why can fetching 64 scattered vectors take much longer than fetching
64 consecutive ones?** The engine maps the vector file into its address
space. Linux manages file data in fixed-size regions called **pages**.
Two neighboring rows can share a page. Widely separated rows can force
Linux to bring many different pages into memory.

- A **minor page fault** means Linux can satisfy the memory access without
  reading the page from storage. A **major page fault** requires I/O.
- **RSS** (resident set size) counts memory currently resident in RAM.
  The table below distinguishes mapped-file RSS from process RSS.
- **p99** estimates the time below which 99% of requests finish. Here one
  request fetches 64 vectors. Each timing is in microseconds (µs).

## Reproduce the experiment

You need Docker on Linux. Run the commands from the repository root.
The build can download dependencies. The test containers run with the
network disabled and remove themselves on exit.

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
each process. The local observations can include pages left in memory by earlier reads.

## Read the measurements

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

For the 64-row block reader, sequential p99 was 270 µs (0.27 ms).
Random p99 was 8,320 µs (8.32 ms), about 31 times as long for the same
number of returned values. The major fault counts are totals over a pattern.
They help explain why batching alone does little for scattered reads.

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
