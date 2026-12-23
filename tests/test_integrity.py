"""Binary file validation before serving rows."""
import pytest

from vec_db.storage import VecStore


@pytest.mark.parametrize("damage", ["short", "missing", "version", "row", "header", "crc"])
def test_damage(tmp_path, damage):
    """Corrupt primary data is rejected without modifying it."""
    path = tmp_path / "vectors.bin"
    db = VecStore(path, 2, 4)
    db.add([1, 0])
    db.close()
    data = bytearray(path.read_bytes())
    if damage == "short":
        del data[5:]
    elif damage == "missing":
        del data[-1:]
    else:
        data[{"version": 8, "row": 40, "header": 12, "crc": 36}[damage]] ^= 1
    path.write_bytes(data)
    with pytest.raises(ValueError):
        VecStore(path, 2, 4)
    assert path.read_bytes() == data
