[Docs](../README.md) / [Project guide](README.md)

# 0. Your first search, by hand and in Python

You want an iced drink with sweetness **6** and acidity **7**. Both scales
run from 0 to 10. Keep the order fixed. `[6, 7]` and `[7, 6]` ask for
different things.

| Drink | Sweetness | Acidity | Iced? |
| --- | ---: | ---: | --- |
| Tea | 2 | 1 | Yes |
| Lemonade | 6 | 8 | Yes |
| Cider | 6 | 7 | No |

A drink is one **record**. Its name is the **ID** you can use to fetch it.
The two ratings form a **vector**. Each position is one **dimension**.
The iced flag is extra information called **metadata**. You want to exclude
warm drinks completely, so keep that flag out of the distance calculation.

## Find the closest point

Read across for sweetness and up for acidity. The query and cider occupy
the same point.

```text
acidity
  8 |                       L  lemonade (6, 8)
  7 |                       Q  query and cider (6, 7)
  6 |
  5 |
  4 |
  3 |
  2 |
  1 |       T  tea (2, 1)
  0 +------------------------
    0   1   2   3   4   5   6  sweetness
```

1. Apply the **filter**. Only tea and lemonade are eligible.
2. Measure the straight-line gap to each eligible drink. This is **Euclidean
   distance**, also called **L2**. Square the gaps, add them and take the
   square root. Squaring keeps opposite signs from cancelling out.
3. Sort by increasing distance. Keep up to **k** results. With `k=1` you
   want the nearest neighbor.

| Drink | Calculation | Distance |
| --- | --- | ---: |
| Tea | √((6 − 2)² + (7 − 1)²) = √(16 + 36) | 7.211… |
| Lemonade | √((6 − 6)² + (7 − 8)²) = √(0 + 1) | 1 |
| Cider | Excluded before scoring. Without the filter both gaps are zero. | Excluded |

**Lemonade wins.** If you picked the closest drink first and filtered it
afterwards, you would discard cider and return nothing. That would miss a
valid answer.

## Run the same calculation in Slate

Complete [setup](../README.md#set-up-once). Paste this entire block into
a terminal from the repository root. The shell passes everything between
the two `PY` markers to Python.

```sh
uv run --frozen python - <<'PY'
from tempfile import TemporaryDirectory
from vec_db import Catalog

with TemporaryDirectory() as root:
    catalog = Catalog(root, owner="demo")
    with catalog.create("drinks", dim=2, space="l2", capacity=8) as drinks:
        drinks.add([2, 1], record_id="tea", metadata={"iced": True})
        drinks.add([6, 8], record_id="lemonade", metadata={"iced": True})
        drinks.add([6, 7], record_id="cider", metadata={"iced": False})

    with catalog.open("drinks") as drinks:
        q = [6, 7]
        print(drinks.get("tea").tolist())
        print(drinks.query(q, k=1, where={"iced": True}))
        print(drinks.query(q, k=1))
        print(drinks.query(q, k=2, where={"iced": True}, max_distance=0.5))
PY
```

```text
[2.0, 1.0]
[{'id': 'lemonade', 'distance': 1.0}]
[{'id': 'cider', 'distance': 0.0}]
[]
```

- `Catalog` groups named collections under one owner. A **collection**
  contains records that share a dimension and default scoring rule.
  `capacity=8` gives this example eight physical slots.
- The first `with` around the collection closes it after the inserts. The
  second opens the same files. The records survive that close. Python removes
  the whole temporary directory when the outermost block ends.
- `get` reads a known ID. `query` finds IDs from a vector. Its exact scan
  scores every eligible record. A query does not add a fourth drink.
- `max_distance` is an inclusive limit. No iced drink is within 0.5.
  The empty list is a valid answer even though you asked for two results.

## Change one thing

Before running each edit, predict what will print. Change just the last
`print` line in the block and run the whole block again.

| Try | What to look for |
| --- | --- |
| `print(drinks.query(q, k=2, where={"iced": True}, max_distance=1))` | Lemonade sits exactly on the cutoff and stays in the result. |
| `print(drinks.query([2, 2], k=1))` | Compare with the third output line. Moving the query from `[6, 7]` to `[2, 2]` makes tea the nearest drink at distance 1. |
| `print(drinks.query(q, k=5, where={"iced": 1}))` | The result is empty. The filter distinguishes JSON numbers from booleans. |

For this dataset we chose the features by hand. For text, an **encoder**
converts a passage into a vector. The database can use the same steps once
the query and records share an encoder. [Chapter 4](04-tech-stack.md)
shows what one simple text encoder computes.

**Next** · [1. How the pieces fit together](01-architecture.md)
