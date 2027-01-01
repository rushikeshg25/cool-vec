[Docs](../README.md) / [Project guide](README.md)

# 4. From words to numbers to bytes

The database can compare numbers once an application supplies them. In
the drinks example you rated sweetness and acidity. For a text search,
software has to choose the numbers. The choice determines what a close
match means.

## Build a tiny text search

A **token** is a piece of text. Orbit's local encoder uses words as tokens.
It lowercases them, drops some common words and simplifies some plurals.
An **embedding** represents an input as a vector. For the local encoder
you can read the meaning of every position.

Take the descriptions `hot tea`, `iced tea` and `iced lemonade`. Use `iced tea`
as the query. Here are the word counts before weighting.

| Text | hot | iced | lemonade | tea |
| --- | ---: | ---: | ---: | ---: |
| hot tea | 1 | 0 | 0 | 1 |
| iced tea | 0 | 1 | 0 | 1 |
| iced lemonade | 0 | 1 | 1 | 0 |
| Query | 0 | 1 | 0 | 1 |

The [Orbit encoder](../../playground/corpus.py) uses **TF-IDF**, short for
term frequency and inverse document frequency. Repeating a word increases
its weight with diminishing returns. Words that appear in fewer descriptions
get more weight. Here, `hot` appears once and `tea` appears twice.

Run the actual encoder with the query last. Its vocabulary includes all
four inputs. Only the three descriptions count toward document frequency.

```sh
uv run --frozen python - <<'PY'
from tempfile import TemporaryDirectory
from playground.corpus import encode, tokens
from vec_db import VecDB

texts = ["hot tea", "iced tea", "iced lemonade"]
query = "iced tea"
matrix = encode([*texts, query])
print(tokens(query))
print([[round(float(x), 2) for x in row] for row in matrix])
with TemporaryDirectory() as root:
    with VecDB(root, dim=matrix.shape[1], capacity=3, space="cosine") as db:
        db.add_batch(matrix[:-1])
        hit = db.exact(matrix[-1], k=1)[0]
        print(texts[hit["id"]], hit["distance"])
PY
```

```text
['iced', 'tea']
[[1.17, 0.0, 0.0, 0.89], [0.0, 0.89, 0.0, 0.89], [0.0, 0.89, 1.17, 0.0], [0.0, 0.89, 0.0, 0.89]]
iced tea 0.0
```

The **matrix** is a table of numbers. Each row represents one text.
`shape[1]` counts columns, `[:-1]` selects all the stored descriptions
and `[-1]` selects the query. The matching description and query point in
the same direction, giving a cosine distance of zero.

Change the query to `"chilled brew"`. Neither query word occurs in the
descriptions. Each cosine distance becomes 1 and the lowest slot wins
the tie. An exact search can be mathematically correct and still give
an unhelpful answer. The representation lost the relationship between
the words.

## Choose where the numbers come from

| Path | How the numbers are made | Consequence |
| --- | --- | --- |
| Drinks and [Flavor Lab](../playground.md) | People assign ratings with known meanings. | A change of one unit is easy to explain. |
| [Orbit](../../playground/search.py) offline | Rebuild the weighted vocabulary from the current texts and query. | Keep all rows in the same vocabulary. New words can change the column order and dimension. |
| HTTP with `EMBEDDING_PROVIDER=demo` | The text seeds a repeatable pseudo-random generator. | Useful for testing login and persistence. Similar phrases need not be close. |
| HTTP with `EMBEDDING_PROVIDER=gemini` | [The provider](../../vec_db/embeddings.py) sends text to an external embedding model. | Requires provider access. Keep the same model and normalization for indexing and querying. |

Both HTTP options declare 3,072 dimensions. Equal dimensions alone do not
make two models compatible. Slate records the service's embedding identity
in `embedding.json`. Follow [embedding compatibility](../operations.md#embedding-compatibility)
when switching models. The embedded engine can work entirely offline.

## What occupies memory?

Python coordinates the calls. **NumPy** stores a rectangular array of
numbers with one data type. A **float32** occupies four bytes. Three
drinks with two ratings use `3 × 2 × 4 = 24` bytes of raw values. A single
3,072-dimensional row uses 12,288 bytes. File capacity, checksums, indexes,
metadata and working memory all cost extra.

- [VecStore](../../vec_db/storage/vec_store.py) **memory-maps** the file.
  Linux brings regions of the file into RAM as the program accesses them.
  Jumping across a large cold file can take longer than reading nearby
  rows. See the [paging measurements](../paging.md).
- The [exact scanner](../../vec_db/storage/exact.py) converts blocks to
  **float64** for arithmetic. The extra precision helps when accumulating
  many terms. It cannot recover precision already lost on insertion.
- **hnswlib** supplies a native graph in memory. This explains the C++
  build dependency and why a mapped vector file still needs a RAM budget.
  Slate implements IVF-Flat and PQ with NumPy.

## Where do the other tools fit?

SQLite keeps collection mappings on the local machine. For the HTTP service,
Uvicorn listens for requests, FastAPI dispatches them, Pydantic validates
request data and SQLAlchemy accesses the service database. The local
[HTTP walkthrough](../api-demo.md) uses SQLite. The [operations guide](../operations.md)
also covers PostgreSQL.

[pyproject.toml](../../pyproject.toml) declares the packages.
[uv.lock](../../uv.lock) records the resolved versions. The
[Makefile](../../Makefile) wraps common commands. [Dockerfile](../../Dockerfile)
builds the service image. None of the examples above requires Docker.

[Previous · Source map](03-structure.md) · [Next · Choose and measure a search method](05-decisions.md)
