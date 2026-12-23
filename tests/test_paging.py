"""Check detached read buffers and bounded selection."""
import numpy as np
import pytest

from experiments.paging import build, measure, read, values


@pytest.mark.parametrize("backend,block", [("store", 1), ("store", 64), ("graph", 64)])
def test_reads(tmp_path, backend, block):
    """An unsorted gather with repeated IDs survives close."""
    target = build(tmp_path / "rows", backend, 80, 32)
    ids = [75, 1, 0, 49] * 16
    result = measure(target, [ids]*3, 32, block)
    assert result["checked"] == 192
    rows = read(target, ids, block)
    if backend == "store":
        target.close()
    np.testing.assert_array_equal(rows, values(ids, 32))
