"""Low-level binary vector storage using memory-mapped files."""
import fcntl
import hashlib
from functools import wraps
import mmap
import os
import struct
from zlib import crc32
from pathlib import Path
from typing import List

import numpy as np

from .locks import ReadWriteLock

MAGIC = b'COOLVEC\x00'  # Fixed 8 bytes
VERSION = 2
HEADER_SIZE = 40  # 36 bytes of fields and a CRC32
DTYPE_FLOAT32 = 0


def check_index(idx, count):
    """NumPy treats booleans as masks, even for a single row lookup."""
    if isinstance(idx, bool) or not isinstance(idx, (int, np.integer)) or not 0 <= idx < count:
        raise IndexError(f"Index {idx} out of range [0, {count})")

def validate_vector(vec, dim, cosine=False, *, snapshot=False):
    """Return a finite float32 vector safe for native distance calculations."""
    arr = np.asarray(vec, dtype=np.float32, order="C", copy=True if snapshot else None)
    if arr.shape != (dim,) or not np.isfinite(arr).all():
        raise ValueError(f"Expected {dim} finite components")
    # A quarter of float32 maximum leaves headroom for squared L2 differences.
    squared = np.dot(arr, arr)
    if squared > float.fromhex("0x1.fffffep+125") or (cosine and squared == 0):
        raise ValueError("Unsupported vector magnitude")
    return arr


def reading(method):
    """Pin a consistent view until the complete result has been copied out."""
    @wraps(method)
    def guarded(self, *args, **kwargs):
        if self.owner != os.getpid():
            raise RuntimeError("Reopen the database in the owning process")
        with self.lock.read():
            if self.closed:
                raise RuntimeError("Database is closed")
            return method(self, *args, **kwargs)
    return guarded


def serialized(method):
    """Serialize storage and graph operations under the same reentrant lock."""
    @wraps(method)
    def guarded(self, *args, **kwargs):
        if self.owner != os.getpid():
            raise RuntimeError("Reopen the database in the owning process")
        with self.lock:
            if self.closed:
                raise RuntimeError("Database is closed")
            try:
                return method(self, *args, **kwargs)
            except BaseException as exc:
                # Interrupts bypass ordinary rollback handlers. Invalidate the
                # handle before releasing the lock, even between commit stages.
                if not isinstance(exc, Exception):
                    self.close()
                raise
    return guarded


class VecStore:  # pylint: disable=too-many-instance-attributes
    """Low-level binary vector store with mmap for bounded reads."""

    def __init__(self, path: str, dim: int = 3072, capacity: int = 1_000_000):
        """Initialize the vector store."""
        self.path = Path(path)
        self.dim = dim
        self.capacity = capacity
        self.bytes_per_vec = dim * 4  # float32
        self.n_vecs = 0
        self._fd = None
        self._mm = None
        self._arr = None
        self.closed = False
        self.created = False
        self.lock = ReadWriteLock()
        self.owner = os.getpid()
        if dim <= 0 or not 0 < capacity <= 0xffffffff:
            raise ValueError("Invalid dimensions or capacity")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            try:
                self._fd = self.path.open("x+b")
            except FileExistsError:
                self._fd = self.path.open("r+b")  # pylint: disable=consider-using-with
                initialize = self._open_existing
            else:
                self.created = True
                initialize = self._create_new
            try:
                fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError("Vector store is locked by another writer") from exc
            initialize()
        except BaseException:
            self.close()
            raise

    def _create_new(self):
        """Create a new vector store file."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        total_bytes = self._file_size()

        # Write header
        self._fd.write(self._header(0))
        # Punch file to full size (sparse on supported filesystems)
        self._fd.seek(total_bytes - 1)
        self._fd.write(b'\x00')
        self._fd.flush()
        os.fsync(self._fd.fileno())

        self._setup_mmap()
        self.n_vecs = 0

    def _open_existing(self):
        """Open an existing vector store file and validate its header."""
        header = self._read_header()

        if header['magic'] != MAGIC:
            raise ValueError(f"Invalid magic: expected {MAGIC!r}, got {header['magic']!r}")
        if header['version'] != VERSION:
            raise ValueError(f"Unsupported version: {header['version']}")
        if header['dim'] != self.dim:
            raise ValueError(f"Dimension mismatch: expected {self.dim}, file has {header['dim']}")
        if header['dtype'] != DTYPE_FLOAT32:
            raise ValueError(f"Unsupported dtype: {header['dtype']}")

        self.capacity = header['capacity']
        self.n_vecs = header['n_vecs']
        if self.n_vecs > self.capacity:
            raise ValueError("Vector count exceeds capacity")
        if not self.capacity or os.fstat(self._fd.fileno()).st_size != self._file_size():
            raise ValueError("Invalid vector file length or capacity")
        self._setup_mmap()
        for idx in range(self.n_vecs):
            expected, = struct.unpack_from("<I", self._mm, self._crc_offset(idx))
            if crc32(self._arr[idx]) != expected:
                raise ValueError(f"Vector checksum mismatch at row {idx}")

    def _crc_offset(self, idx):
        return HEADER_SIZE + self.capacity * self.bytes_per_vec + idx * 4

    @reading
    def prefix(self, count):
        """Bind a stable prefix of verified row checksums to this layout."""
        if not 0 <= count <= self.n_vecs:
            raise ValueError("Missing checkpoint rows")
        digest = hashlib.sha256(struct.pack("<QQQ", self.dim, self.capacity, count))
        digest.update(self._mm[self._crc_offset(0):self._crc_offset(count)])
        return digest.digest()

    @reading
    def fingerprint(self):
        """Identify the published header and verified row checksums."""
        digest = hashlib.sha256(self._mm[:HEADER_SIZE])
        digest.update(self._mm[self._crc_offset(0):self._crc_offset(self.n_vecs)])
        return digest.hexdigest()

    def _file_size(self):
        return self._crc_offset(self.capacity)

    def _header(self, count):
        fields = struct.pack("<8sIQQII", MAGIC, VERSION, count, self.dim,
                             DTYPE_FLOAT32, self.capacity)
        return fields + struct.pack("<I", crc32(fields))

    def _read_header(self) -> dict:
        """Read and unpack the file header."""
        self._fd.seek(0)
        raw = self._fd.read(HEADER_SIZE)
        if len(raw) < HEADER_SIZE:
            raise ValueError("File too small to contain a valid header")

        magic, version, n_vecs, dim, dtype, capacity = struct.unpack("<8sIQQII", raw[:-4])
        if version == 1:
            raise ValueError("Version 1 requires offline export and reimport")
        if raw[-4:] != struct.pack("<I", crc32(raw[:-4])):
            raise ValueError("Invalid header checksum (including count)")
        return {
            'magic': magic,
            'version': version,
            'n_vecs': n_vecs,
            'dim': dim,
            'dtype': dtype,
            'capacity': capacity,
        }

    def _setup_mmap(self):
        """Set up memory-mapping for the file."""
        self._mm = mmap.mmap(self._fd.fileno(), 0)
        # numpy view over the data region (after the header)
        self._arr = np.ndarray(
            shape=(self.capacity, self.dim),
            dtype=np.float32,
            buffer=self._mm,
            offset=HEADER_SIZE,
        )

    @serialized
    def add(self, vec: List[float]) -> int:
        """Add a vector to the store and return its index."""
        if self.n_vecs >= self.capacity:
            raise RuntimeError(f"Store is full ({self.capacity} vectors)")

        arr = validate_vector(vec, self.dim)
        idx = self.n_vecs
        self.add_batch(arr.reshape(1, self.dim))
        return idx

    @serialized
    def add_batch(self, rows):
        """Write one contiguous group before exposing its final count."""
        start, end = self.n_vecs, self.n_vecs + len(rows)
        if end > self.capacity:
            raise RuntimeError("Insufficient vector capacity")
        with np.errstate(over="ignore"):
            rows = np.asarray(rows, dtype=np.float32)
        if rows.shape != (len(rows), self.dim) or not np.isfinite(rows).all():
            raise ValueError("Invalid vector batch")
        self._arr[start:end] = rows
        for idx in range(start, end):
            struct.pack_into("<I", self._mm, self._crc_offset(idx), crc32(self._arr[idx]))
        self._mm.flush()
        self._mm[:HEADER_SIZE] = self._header(end)
        self._mm.flush(0, HEADER_SIZE)
        os.fsync(self._fd.fileno())
        self.n_vecs = end

    @reading
    def get(self, i: int) -> np.ndarray:
        """Retrieve a vector by its index."""
        check_index(i, self.n_vecs)
        return self._arr[i].copy()

    @reading
    def get_batch(self, ids: List[int]) -> np.ndarray:
        """Retrieve multiple vectors by their indices."""
        if isinstance(ids, np.ndarray) and ids.ndim == 1 and ids.dtype.kind in "iu":
            if ids.size and (ids.min() < 0 or ids.max() >= self.n_vecs):
                raise IndexError("Index outside stored rows")
            return self._arr[ids]
        if not isinstance(ids, list):
            ids = list(ids)
        for i in ids:
            check_index(i, self.n_vecs)
        return self._arr[ids]

    def close(self):
        """Close the file descriptor and memory-mapping."""
        with self.lock:
            if self.closed:
                return
            self.closed = True
            self._arr = None
            try:
                if self._mm:
                    self._mm.close()
            finally:
                if self._fd:
                    self._fd.close()

    def __len__(self):
        """Return the number of vectors in the store."""
        return self.n_vecs

    def __del__(self):
        """Ensure the store is closed upon deletion."""
        self.close()
