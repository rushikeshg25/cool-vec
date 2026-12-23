"""Crash and header checks."""
import os
import struct
import subprocess
import sys

import pytest

from vec_db.storage import VecStore


def test_abrupt_exit(tmp_path):
    """An acknowledged append survives without close or destructors."""
    path = tmp_path / "vectors.bin"
    subprocess.run([sys.executable, "-c", """
import os, sys
from vec_db.storage import VecStore
store = VecStore(sys.argv[1], 2, 4)
store.add([1, 0])
os._exit(0)
""", str(path)], check=True, env=dict(os.environ))
    reopened = VecStore(path, 2, 4)
    assert reopened.add([0, 1]) == 1
    assert list(reopened.get(0)) == [1, 0]
    reopened.close()


def test_invalid_count(tmp_path):
    """Refuse a header that claims more rows than the mapping holds."""
    path = tmp_path / "vectors.bin"
    VecStore(path, 2, 4).close()
    with path.open("r+b") as file:
        file.seek(12)
        file.write(struct.pack("<Q", 5))
    with pytest.raises(ValueError, match="count"):
        VecStore(path, 2, 4)
