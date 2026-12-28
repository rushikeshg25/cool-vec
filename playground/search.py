"""Run the actual embedded engine against the current atlas."""
import tempfile
from time import perf_counter

import numpy as np
from pydantic import BaseModel, Field

from vec_db import VecDB
from .corpus import encode, tokens


class World(BaseModel):
    """Editable point in the current tab."""
    name: str = Field(min_length=1, max_length=32)
    group: str = Field(min_length=1, max_length=16)
    text: str = Field(min_length=1, max_length=400)


class Request(BaseModel):
    """A bounded scratch index, rebuilt independently on every request."""
    worlds: list[World] = Field(min_length=1, max_length=60)
    query: str = Field(min_length=1, max_length=460)
    k: int = Field(default=5, ge=1, le=10)
    approximate: bool = False


def explore(request, embed=encode):
    """Return exact scores for layout and independently ranked search hits."""
    texts = [f"{w.name} {w.group} {w.text}" for w in request.worlds]
    matrix = np.asarray(embed([*texts, request.query]), dtype="f")
    if (matrix.ndim != 2 or len(matrix) != len(texts)+1 or not 1 <= matrix.shape[1] <= 8192
            or not np.isfinite(matrix).all()):
        raise ValueError("Invalid embedding output")
    with tempfile.TemporaryDirectory() as directory:
        with VecDB(directory, matrix.shape[1], len(texts)) as db:
            db.add_batch(matrix[:-1])
            start = perf_counter()
            hits = (db.search if request.approximate else db.exact)(matrix[-1], request.k)
            latency = (perf_counter()-start)*1000
            exact = db.exact(matrix[-1], len(texts))
    return {"hits": hits, "scores": {m["id"]: 1-m["distance"] for m in exact},
            "milliseconds": latency, "tokens": tokens(request.query),
            "dims": matrix.shape[1], "vector": matrix[-1, :64].tolist()}
