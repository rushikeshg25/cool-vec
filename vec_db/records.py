"""Collection-level record identities and metadata backed by local SQLite."""
from itertools import batched
import json
import math
import sqlite3

from . import attributes
from .storage import VecDB
from .storage.files import write_json
from .storage.vec_store import reading, serialized

# Only serialized SQLite builds allow simultaneous use of a single connection.
registry_read = reading if sqlite3.threadsafety == 3 else serialized


def key_for(value):
    """Keep integer and string keys distinct, even for numeric strings."""
    if isinstance(value, str) and 0 < len(value) <= 256:
        return json.dumps(value)
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 2**63:
        return str(value)
    raise ValueError("Expected a nonempty string or nonnegative integer ID")


def validate_json(value):
    """Reject lossy conversions such as numeric object keys and tuples."""
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ValueError("Metadata keys must be strings")
            validate_json(child)
    elif isinstance(value, list):
        for child in value:
            validate_json(child)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Expected a finite number")
    elif value is not None and not isinstance(value, (int, str)):
        raise ValueError("Expected JSON metadata")


def equal(left, right):
    """Use JSON types, including distinct boolean and numeric domains."""
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(equal(v, right[k]) for k, v in left.items())
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(equal(a, b) for a, b in zip(left, right))
    return isinstance(left, bool) == isinstance(right, bool) and left == right


class Collection:  # pylint: disable=too-many-public-methods
    """The local mapping commits visibility after durable vector insertion."""

    def __init__(self, directory, config):
        self.engine = VecDB(directory, defer_index=True, **config)
        self.lock, self.owner = self.engine.lock, self.engine.owner
        self.sql = None
        try:
            marker = directory / "registry.json"
            registry = directory / "records.db"
            if marker.exists() and not registry.is_file():
                raise ValueError("Missing collection registry")
            self.sql = sqlite3.connect(registry, check_same_thread=False, cached_statements=0)
            self._initialize(marker.exists())
            self._indexed = attributes.indexes(self.sql)
            if not marker.exists():
                write_json(marker, {"version": 1})
        except BaseException:
            self.close()
            raise

    def _initialize(self, existing):
        with self.sql:
            self.sql.execute("BEGIN IMMEDIATE")
            if existing:
                tables = self.sql.execute("SELECT name FROM sqlite_master WHERE type='table'")
                if not {"records", "counter"}.issubset(name for name, in tables):
                    raise ValueError("Incomplete collection registry")
            self.sql.execute("CREATE TABLE IF NOT EXISTS records ("
                             "key TEXT PRIMARY KEY, slot INTEGER UNIQUE, attrs TEXT NOT NULL)")
            self.sql.execute("CREATE TABLE IF NOT EXISTS counter (next INTEGER NOT NULL)")
            if not self.sql.execute("SELECT 1 FROM counter").fetchone():
                if existing:
                    raise ValueError("Incomplete collection registry")
                # Adopt existing numeric labels once on a pre-registry collection.
                self.sql.execute("INSERT INTO counter VALUES (?)", (self.engine.count,))
                self.sql.executemany("INSERT INTO records VALUES (?, ?, '{}')",
                                     ((str(i), None if i in self.engine.deleted else i)
                                      for i in range(self.engine.count)))
        self._reconcile()

    def _reconcile(self):
        if self.engine.closed:
            # Preserve the original storage error. Reconcile on the next open.
            self.close()
            return
        rows = self.sql.execute("SELECT slot FROM records WHERE slot IS NOT NULL")
        live = {slot for slot, in rows}
        if any(i < 0 or i >= self.engine.count or i in self.engine.deleted for i in live):
            raise ValueError("Invalid collection mapping")
        self.engine.quarantine(set(range(self.engine.count)) - live - self.engine.deleted)

    @property
    def closed(self):
        """Stop registry mutations as soon as the engine releases its lock."""
        return self.engine.closed

    @property
    def store(self):
        """Underlying storage for diagnostics."""
        return self.engine.store

    @property
    def hnsw(self):
        """Underlying index for diagnostics."""
        return self.engine.hnsw

    @serialized
    def create_metadata_index(self, field):
        """Backfill a scalar top-level field and track future changes."""
        attributes.configure(self.sql, field, True)
        self._indexed.add(field)

    @serialized
    def drop_metadata_index(self, field):
        """Remove an optional accelerator without changing any records."""
        attributes.configure(self.sql, field, False)
        self._indexed.discard(field)

    @registry_read
    def metadata_indexes(self):
        """List indexed field names in stable order."""
        return sorted(self._indexed)

    def _reserve(self, record_id, metadata):
        if not isinstance(metadata, dict):
            raise ValueError("Expected a metadata object")
        validate_json(metadata)
        if record_id is None:
            record_id, = self.sql.execute("SELECT next FROM counter").fetchone()
            lookup = "SELECT 1 FROM records WHERE key=?"
            while self.sql.execute(lookup, (str(record_id),)).fetchone():
                record_id += 1
            self.sql.execute("UPDATE counter SET next=?", (record_id + 1,))
        try:
            self.sql.execute("INSERT INTO records VALUES (?, NULL, ?)",
                             (key_for(record_id), json.dumps(metadata, allow_nan=False)))
        except sqlite3.IntegrityError as exc:
            raise ValueError("Duplicate record ID") from exc
        return record_id

    def _assign(self, key, slot):
        self.sql.execute("UPDATE records SET slot=? WHERE key=?", (slot, key_for(key)))

    @serialized
    def add(self, vector, *, record_id=None, metadata=None):
        """Insert a new public key. Previously used IDs remain reserved."""
        try:
            with self.sql:
                key = self._reserve(record_id, {} if metadata is None else metadata)
                self._assign(key, self.engine.add(vector))
            return key
        except Exception:
            self._reconcile()
            raise

    @serialized
    def add_batch(self, records):
        """Reserve all IDs before publishing vectors and their mappings."""
        if not 1 <= len(records) <= 128:
            raise ValueError("Expected 1 to 128 records")
        try:
            with self.sql:
                keys = [None] * len(records)
                order = sorted(range(len(records)),
                               key=lambda i: records[i].get("record_id") is None)
                for i in order:
                    row = records[i]
                    keys[i] = self._reserve(row.get("record_id"), row.get("metadata", {}))
                slots = self.engine.add_batch([r["vector"] for r in records])
                for key, slot in zip(keys, slots):
                    self._assign(key, slot)
            return keys
        except Exception:
            self._reconcile()
            raise

    def _row(self, key):
        row = self.sql.execute("SELECT slot,attrs FROM records WHERE key=? AND slot IS NOT NULL",
                               (key_for(key),)).fetchone()
        if row is None:
            raise KeyError(key)
        return row

    @serialized
    def replace(self, key, vector):
        """Commit a new slot before retiring the original row."""
        old, _ = self._row(key)
        try:
            with self.sql:
                self._assign(key, self.engine.add(vector))
        except Exception:
            self._reconcile()
            raise
        self.engine.delete(old)
        return key

    @serialized
    def delete(self, key):
        """Keep the public key reserved after deletion."""
        slot, _ = self._row(key)
        with self.sql:
            self._assign(key, None)
        self.engine.delete(slot)

    @registry_read
    def get(self, key):
        """Look up a vector by its collection-scoped ID."""
        return self.engine.get(self._row(key)[0])

    @registry_read
    def metadata(self, key):
        """Return an independent copy of the record attributes."""
        return json.loads(self._row(key)[1])

    def _project(self, rows, fields):
        fields = set(fields)
        if fields - {"metadata", "vector"}:
            raise ValueError("Expected metadata or vector")
        slots = [row[1] for row in rows if row]
        vectors = iter(self.engine.get_batch(slots)) if slots and "vector" in fields else None
        results = []
        for row in rows:
            if row is None:
                results.append(None)
                continue
            item = {"id": json.loads(row[0])}
            if "metadata" in fields:
                item["metadata"] = json.loads(row[2])
            if vectors is not None:
                item["vector"] = next(vectors).copy()
            results.append(item)
        return results

    @registry_read
    def get_batch(self, ids, *, fields=("metadata",)):
        """Return ordered records, including duplicates and None for missing keys."""
        if not 1 <= len(ids) <= 128:
            raise ValueError("Expected 1 to 128 IDs")
        keys = [key_for(key) for key in ids]
        marks = ",".join("?" for _ in keys)
        rows = self.sql.execute(
            f"SELECT key,slot,attrs FROM records WHERE slot IS NOT NULL AND key IN ({marks})",
            keys)
        found = {row[0]: row for row in rows}
        return self._project([found.get(key) for key in keys], fields)

    @registry_read
    def list_records(self, *, limit=50, after=None, fields=("metadata",)):
        """Continue strictly after a typed public ID in canonical key order."""
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 128:
            raise ValueError("Expected a page size from 1 to 128")
        cursor = "" if after is None else key_for(after)
        rows = self.sql.execute(
            "SELECT key,slot,attrs FROM records WHERE key>? AND slot IS NOT NULL "
            "ORDER BY key LIMIT ?", (cursor, limit + 1)).fetchall()
        items = self._project(rows[:limit], fields)
        return {"items": items, "next": items[-1]["id"] if len(rows) > limit else None}

    def _results(self, matches):
        results = []
        for block in batched(matches, 256):
            placeholders = ",".join("?" for _ in block)
            keys = dict(self.sql.execute(
                f"SELECT slot,key FROM records WHERE slot IN ({placeholders})",
                [m["id"] for m in block]))
            results.extend({**m, "id": json.loads(keys[m["id"]])} for m in block)
        return results

    @registry_read
    def search(self, vector, k=5, *, metric=None, weights=None):
        """Return public IDs in approximate ranking order."""
        return self._results(self.engine.search(vector, k, metric=metric, weights=weights))

    def _slots(self, ids):
        """Resolve typed public IDs under the collection lock in bounded SQL queries."""
        for group in batched(map(key_for, ids), 256):
            marks = ",".join("?" for _ in group)
            rows = self.sql.execute(
                f"SELECT slot FROM records WHERE slot IS NOT NULL AND key IN ({marks})", group)
            for slot, in rows:
                yield slot

    @registry_read
    def pq_search(self, vector, k=5, *, eligible=None, **options):
        """Rerank quantized candidates and return public IDs."""
        slots = None if eligible is None else self._slots(eligible)
        return self._results(self.engine.pq_search(vector, k, slots, **options))

    @registry_read
    def ivf_search(self, vector, k=5, *, eligible=None, **options):
        """Search the collection's inverted lists and return logical IDs."""
        slots = None if eligible is None else self._slots(eligible)
        return self._results(self.engine.ivf_search(vector, k, slots, **options))

    @registry_read
    def exact(self, vector, k=5, *, metric=None, weights=None):
        """Return public IDs in exact ranking order."""
        return self._results(self.engine.exact(vector, k, metric=metric, weights=weights))

    @registry_read
    def query(  # pylint: disable=too-many-arguments
        self, vector, k=5, *, where=None, max_distance=None, metric=None, weights=None
    ):
        """Match a conjunction of top-level metadata equality predicates."""
        if where is not None and not isinstance(where, dict):
            raise ValueError("Expected an object filter")
        validate_json(where)

        def eligible():
            rows = self.sql.execute(*attributes.select_candidates(self._indexed, where))
            for slot, encoded in rows:
                attrs = json.loads(encoded)
                if all(key in attrs and equal(attrs[key], v) for key, v in where.items()):
                    yield slot

        matches = self.engine.exact(vector, k, eligible() if where else None,
                                    metric=metric, weights=weights)
        return self._results([m for m in matches
                              if max_distance is None or m["distance"] <= max_distance])

    @serialized
    def checkpoint(self):
        """Checkpoint the collection's index."""
        self.engine.checkpoint()

    def close(self):
        """Release both storage handles."""
        with self.lock:
            if self.sql is not None:
                self.sql.close()
            self.engine.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()
