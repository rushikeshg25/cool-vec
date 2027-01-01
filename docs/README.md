# Slate Vec DB from the ground up

**Which iced drink tastes closest to what I want?** Give each drink two
numbers for sweetness and acidity. Slate can find a close match even when
no iced drink has exactly the numbers you asked for.

That is the basic job of a vector database. It stores ordered lists of
numbers called **vectors**, then finds records whose vectors are close to a
query. You decide what the numbers mean and how to measure closeness.

**[Start with three drinks](project-guide/00-first-search.md)** ·
[Follow the code](project-guide/README.md) ·
[Try the visual demo](playground.md) ·
[Look up a term](#key-terms) · [Find a reference](#reference)

## Set up once

Use Linux, Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).
If `hnswlib` needs to build from source, install a C++ compiler and
development headers for your Python version. If you have a checkout
already, open its root, the directory containing `pyproject.toml`, and
skip the first two commands.

```sh
git clone https://github.com/rushikeshg25/slate-vec-db.git
cd slate-vec-db
uv sync --frozen
uv run --frozen python -c "from vec_db import Catalog; print(Catalog.__name__)"
```

The last line should print `Catalog`. The import is still `vec_db` in
checkouts named `cool-vec`. Run the remaining commands from the same root.
The first lessons use temporary directories. You need no server, account,
model, credentials or external database.

If the project environment already exists and `uv` is missing from
your shell, use `.venv/bin/python` in place of `uv run --frozen python`
for the Python examples. The `make` targets use `uv` directly.

## Learn in order

| Chapter | What you will be able to do |
| --- | --- |
| 0. [Calculate your first search](project-guide/00-first-search.md) | Predict the winner on paper, run the query and explain the output. |
| 1. [See what the database stores](project-guide/01-architecture.md) | Separate a vector, a public ID, metadata and a slot on disk. |
| 2. [Follow one record](project-guide/02-flow.md) | Trace an insert, a filtered search, replacement, deletion and restart. |
| 3. [Read the implementation](project-guide/03-structure.md) | Find the function and test responsible for each step. |
| 4. [Understand the tools](project-guide/04-tech-stack.md) | Explain how text becomes numbers, how a file becomes an array and where SQL fits. |
| 5. [Choose a search method](project-guide/05-decisions.md) | Cause an approximate search to miss a neighbor, repair it and calculate recall. |

If you prefer to experiment first, run `make demo` and open
[Flavor Lab](http://127.0.0.1:8787/). Move one slider at a time.
[The walkthrough](playground.md) explains each result and how to stop the demo.

## Key terms

| Term | Meaning in Slate |
| --- | --- |
| Vector, dimension | A list of numbers and the number of positions in that list. `[6, 7]` has two dimensions. |
| Encoder, embedding | An encoder turns input such as text into numbers. The resulting vector is an embedding. |
| Query, neighbor | The query is what you search with. A neighbor is a stored row close to it. |
| Metadata, filter | Extra facts about a record and the rule that decides which records qualify. |
| Metric, distance | The comparison rule and the score it produces. Lower scores rank first. |
| Top k | Up to `k` best matches. A filter or cutoff can leave fewer. |
| Index, candidate | An index organizes records for lookup. A candidate is a record under consideration. |
| Exact, approximate | Exact search compares every eligible row. Approximate search can miss a closer row. |
| Recall@k | The fraction of the exact top `k` IDs a search recovers when `k` matches exist. |
| Slot, public ID | A row's physical position and the stable key a named collection exposes to your application. |
| Commit, checkpoint | A commit makes a change durable in its store. A checkpoint records a new starting point for recovery. |

## Reference

| I want to… | Read |
| --- | --- |
| Add, filter, replace, page through or compact records | [Embedded collections](collections.md) |
| Pick a distance, tune an index or search bits | [Search and scoring](search.md) |
| Send a request, log in or try Postman | [HTTP demo](api-demo.md) |
| Identify a file, understand a crash or inspect counters | [Storage and recovery](storage.md) |
| Run the service, handle retries or restore a backup | [Operations](operations.md) |
| Measure speed and accuracy together | [Benchmarks](benchmarks.md) |
| Understand slow reads when RAM is limited | [Paging experiment](paging.md) |
| Separate shipped behavior from future experiments | [Roadmap](roadmap.md) and [historical notes](archive/README.md) |

## When a result surprises you

- **No matches.** Remove the distance cutoff and try an exact query with the
  same filter. Check the [metadata types](collections.md#filter-by-metadata).
  An absent field, `null`, `false` and `0` can produce different results.
- **Unexpected ranking.** Check the order, scale and meaning of the numbers.
  Then check the [metric](search.md#metrics). Two vectors of the same length
  can come from incompatible models.
- **Different approximate results.** Compare the same eligible IDs with
  [exact search](project-guide/05-decisions.md). Check the last position for ties.
- **An existing store will not open.** Stop other writers. Preserve the full
  directory and any paired SQL database. Check the [recovery guide](storage.md)
  before changing files. `make clean` deletes the local `data/` directory.
