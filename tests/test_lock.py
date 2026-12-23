"""One writer per path and serialized requests."""
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys

import pytest

from vec_db import VecDB
from vec_db.storage import VecStore


def test_exclusive_open(engine, tmp_path):
    """Reject conflicting handles even in another process."""
    path = tmp_path / "vectors.bin"
    with pytest.raises(RuntimeError, match="locked"):
        VecStore(path, 2, 16)
    code = "from vec_db import VecDB; import sys; db = VecDB(sys.argv[1], 2, 16)"
    command = [sys.executable, "-c", code, str(tmp_path)]
    result = subprocess.run(command, capture_output=True, check=False)
    assert result.returncode and b"locked" in result.stderr
    engine.close()
    subprocess.run(command, check=True)
    VecDB(tmp_path, 2, 16).close()


def test_serial_inserts(engine):
    """Writers keep their own row even with competing requests."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(engine.add, [[1, i] for i in range(12)]))
    assert sorted(ids) == list(range(12))
    for value, row_id in enumerate(ids):
        assert engine.get(row_id)[1] == value
    engine.close()
    with pytest.raises(RuntimeError, match="closed"):
        engine.search([1, 0])
