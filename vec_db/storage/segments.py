"""Optional fixed-size v2 segments. The first file owns the writer lock."""
from contextlib import suppress
import hashlib
import json
import os
import re
from uuid import uuid4

import numpy as np

from .files import write_json
from .vec_store import VecStore, check_index


class Segments:
    """Translate a global append position to a segment and local row."""

    def __init__(self, directory, dim, capacity):
        self.manifest = directory / "segments.json"
        first = directory / "vectors.bin"
        if self.manifest.exists() and not first.is_file():
            raise ValueError("Missing first segment")
        primary = VecStore(first, dim, capacity)
        self.parts = [primary]
        self.lock, self.owner = primary.lock, primary.owner
        self.width = primary.capacity
        self.dim = dim
        try:
            self._open()
            self.count = sum(map(len, self.parts))
        except BaseException:
            self.close()
            raise

    def _open(self):
        if not self.manifest.exists():
            if any(self.manifest.parent.glob("part-*.bin")):
                raise ValueError("Missing segment manifest")
            self._publish()
            return
        schema = json.loads(self.manifest.read_text("utf8"))
        if schema["version"] != 1 or schema["width"] != self.width:
            raise ValueError("Incompatible segment manifest")
        if len(set(schema["files"])) != len(schema["files"]):
            raise ValueError("Duplicate segment")
        for name in schema["files"]:
            path = self.manifest.parent / name
            if not re.fullmatch(r"part-[0-9a-f]{32}\.bin", name) or not path.is_file():
                raise ValueError("Missing or invalid segment")
            part = VecStore(path, self.dim, self.width)
            self.parts.append(part)
            if part.capacity != self.width or (len(part) and len(self.parts[-2]) < self.width):
                raise ValueError("Inconsistent segment boundaries")

    def _publish(self):
        write_json(self.manifest, {"version": 1, "width": self.width,
                                   "files": [part.path.name for part in self.parts[1:]]})

    @property
    def bytes_per_vec(self):
        """All parts use the same row format."""
        return self.parts[0].bytes_per_vec

    @property
    def created(self):
        """Only segment zero establishes a new store."""
        return self.parts[0].created

    @property
    def capacity(self):
        """Currently provisioned storage across all segments."""
        return self.width * len(self.parts)

    def reserve(self, required):
        """Sync new files before publishing the layout and accepting a log entry."""
        while required > self.capacity:
            part = None
            path = self.manifest.parent / f"part-{uuid4().hex}.bin"
            try:
                part = VecStore(path, self.dim, self.width)
                with path.open("r+b") as stream:
                    os.posix_fallocate(stream.fileno(), 0, path.stat().st_size)
                    os.fsync(stream.fileno())
            except BaseException:
                if part is not None:
                    part.close()
                path.unlink(missing_ok=True)
                raise
            self.parts.append(part)
            try:
                self._publish()
            except OSError:
                # Directory sync can fail after rename. Only discard a file
                # known to be absent from the currently visible layout.
                with suppress(OSError, ValueError, KeyError):
                    if path.name not in json.loads(self.manifest.read_text("utf8"))["files"]:
                        path.unlink()
                raise

    def add(self, row):
        """Materialize a reserved slot during insert or replay."""
        offset = len(self)
        self.parts[offset // self.width].add(row)
        self.count += 1
        return offset

    def add_batch(self, rows):
        """Preserve input order when a group crosses segment boundaries."""
        start = len(self)
        while len(rows):
            segment, local = divmod(start, self.width)
            size = min(len(rows), self.width - local)
            self.parts[segment].add_batch(rows[:size])
            start += size
            self.count += size
            rows = rows[size:]

    def get(self, idx):
        """Look up one global row."""
        check_index(idx, len(self))
        segment, local = divmod(idx, self.width)
        return self.parts[segment].get(local)

    def get_batch(self, ids):
        """Group reads by segment and restore the original ordering."""
        groups = {}
        ids = list(ids)
        count = len(self)
        for pos, idx in enumerate(ids):
            check_index(idx, count)
            segment, local = divmod(idx, self.width)
            groups.setdefault(segment, []).append((pos, local))
        rows = np.empty((len(ids), self.dim), dtype=np.float32)
        for segment, pairs in groups.items():
            positions, indexes = zip(*pairs)
            rows[list(positions)] = self.parts[segment].get_batch(list(indexes))
        return rows

    def fingerprint(self):
        """Include segment ordering in the snapshot identity."""
        digest = hashlib.sha256()
        for part in self.parts:
            digest.update(part.fingerprint().encode())
        return digest.hexdigest()

    def close(self):
        """Release the primary lock last."""
        for part in reversed(self.parts):
            part.close()

    def __len__(self):
        return self.count
