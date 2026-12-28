"""Single-writer redo log. Only the atomically published prefix is committed."""
import hashlib
import json
import os
import struct
from zlib import crc32

import numpy as np

from .files import write_json

# Sequence, append slot (-1 for delete), retired slot (-1 for insert), byte length.
FRAME = struct.Struct("<QqqI")
CHECK = struct.Struct("<I")


class Journal:
    """Durably record a mutation before materializing its row or tombstone."""

    def __init__(self, directory, store, deleted):
        self.pointer = directory / "wal.json"
        self.marker_digest = None
        if not self.pointer.exists():
            if (not store.created or any(directory.glob("redo-*.log"))
                    or any(directory.glob("deleted-*.json"))):
                raise ValueError("Missing log commit position")
            self._publish(0, 0, 0, len(store))
        payload, checksum = json.loads(self.pointer.read_text("utf8"))
        if crc32(payload.encode()) != checksum:
            raise ValueError("Invalid log position checksum")
        values = json.loads(payload)
        self.base, self.sequence, self.end, self.rows = values[:4]
        if self.base:
            self.marker_digest = values[4]
            markers = directory / f"deleted-{self.base}.json"
            if not markers.exists() or self._digest(markers) != self.marker_digest:
                raise ValueError("Missing or damaged checkpoint tombstones")
            deleted.update(json.loads(markers.read_text("utf8")))
        self.path = directory / f"redo-{self.base}.log"
        self.recover(store, deleted)

    def _publish(self, base, sequence, end, rows):
        payload = json.dumps([base, sequence, end, rows, self.marker_digest])
        write_json(self.pointer, [payload, crc32(payload.encode())])
        self.base, self.sequence, self.end, self.rows = base, sequence, end, rows

    @staticmethod
    def _digest(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    def checkpoint(self, deleted):
        """Rotate only after the snapshot and tombstones are durable."""
        if self.base == self.sequence:
            return
        old_base, old_log = self.base, self.path
        directory = self.pointer.parent
        markers = directory / f"deleted-{self.sequence}.json"
        write_json(markers, sorted(deleted))
        self.marker_digest = self._digest(markers)
        self._publish(self.sequence, self.sequence, 0, self.rows)
        self.path = directory / f"redo-{self.base}.log"
        old_log.unlink(missing_ok=True)
        (directory / f"deleted-{old_base}.json").unlink(missing_ok=True)

    def append(self, slot, retired, vector):
        """Commit an insert, delete or copy-on-write replacement."""
        self.append_group([(slot, retired, vector)])

    def append_group(self, mutations):
        """One sync and one commit boundary for the entire group."""
        sequence, rows = self.sequence, self.rows
        with self.path.open("ab") as output:
            if output.tell() != self.end:
                raise ValueError("Unexpected log length")
            for slot, retired, vector in mutations:
                sequence += 1
                rows += int(slot >= 0)
                data = b"" if vector is None else vector.tobytes()
                frame = FRAME.pack(sequence, slot, retired, len(data)) + data
                output.write(frame + CHECK.pack(crc32(frame)))
            output.flush()
            os.fsync(output.fileno())
            self._publish(self.base, sequence, output.tell(), rows)

    def _frames(self, stream, width):
        for expected in range(self.base + 1, self.sequence + 1):
            header = stream.read(FRAME.size)
            if len(header) != FRAME.size:
                raise ValueError("Truncated log header")
            sequence, slot, retired, size = FRAME.unpack(header)
            if sequence != expected or size != (width if slot >= 0 else 0):
                raise ValueError("Invalid log record")
            data = stream.read(size)
            if len(data) != size or stream.read(4) != CHECK.pack(crc32(header + data)):
                raise ValueError("Corrupt log frame")
            yield slot, retired, data
        if stream.tell() != self.end:
            raise ValueError("Invalid log boundary")

    def recover(self, store, deleted):
        """Validate the entire committed prefix before materializing missing rows."""
        if self.end and not self.path.exists():
            raise ValueError("Missing committed log")
        if self.path.exists():
            with self.path.open("r+b") as stream:
                if os.fstat(stream.fileno()).st_size < self.end:
                    raise ValueError("Truncated committed log")
                # Check later frames before applying earlier ones to primary storage.
                for _ in self._frames(stream, store.bytes_per_vec):
                    pass
                stream.seek(0)
                for slot, retired, data in self._frames(stream, store.bytes_per_vec):
                    if slot == len(store):
                        store.add(np.frombuffer(data, dtype=np.float32))
                    elif slot >= 0 and (slot > len(store) or store.get(slot).tobytes() != data):
                        raise ValueError("Conflicting log row")
                    if retired >= 0:
                        if retired >= len(store):
                            raise ValueError("Invalid log deletion")
                        deleted.add(retired)
                stream.truncate(self.end)
        if self.rows != len(store):
            raise ValueError("Inconsistent log and store counts")
