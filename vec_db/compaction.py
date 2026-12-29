"""Offline generation switches for a single named collection."""
from contextlib import contextmanager
import fcntl
from itertools import batched
import json
import os
import re
import shutil
from uuid import uuid4

from .records import Collection
from .storage.files import write_json


@contextmanager
def generation_lock(path):
    """Protect pointer resolution until the active data file is locked."""
    descriptor = os.open(path, os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(descriptor)


def current(path):
    """Resolve only direct children of the private collection directory."""
    pointer = path / "current.json"
    name = json.loads(pointer.read_text("utf8")) if pointer.exists() else "data"
    if name != "data" and not re.fullmatch(r"generation-[0-9a-f]{32}", name):
        raise ValueError("Invalid generation pointer")
    directory = path / name
    if directory.is_symlink() or not (directory / "vectors.bin").is_file():
        raise ValueError("Missing collection data")
    return directory


def allocated(directory):
    """Report filesystem allocation including the registry and indexes."""
    return sum(item.stat().st_blocks * 512 for item in directory.iterdir())


def copy_live(source, target):
    """Keep retired keys reserved and translate live slots in bounded groups."""
    source.sql.backup(target.sql)
    with target.sql:
        target.sql.execute("UPDATE records SET attrs='{}' WHERE slot IS NULL")
        target.sql.execute("UPDATE records SET slot=NULL")
        query = "SELECT key,slot FROM records WHERE slot IS NOT NULL ORDER BY slot"
        limit = max(1, min(128, 16 * 1024**2 // source.store.bytes_per_vec))
        for group in batched(source.sql.execute(query), limit):
            old = [slot for _, slot in group]
            new = target.engine.add_batch(source.engine.get_batch(old))
            target.sql.executemany("UPDATE records SET slot=? WHERE key=?",
                                   ((slot, key) for slot, (key, _) in zip(new, group)))
    target.sql.execute("VACUUM")
    target.checkpoint()


def check_contents(directory):
    """Refuse cleanup if a private generation contains unrelated files."""
    pattern = (r"secondary-(?:ivf|pq)-(?:euclidean|cosine)\.npz(?:\.tmp)?|"
               r"vectors\.bin|part-[0-9a-f]{32}\.bin|records\.db|redo-\d+\.log|"
               r"hnsw\.index|(?:hnsw|wal|segments|embedding|registry|deleted(?:-\d+)?)\.json")
    for item in directory.iterdir():
        if item.is_symlink() or not item.is_file() or not re.fullmatch(pattern, item.name):
            raise ValueError("Unexpected file in private generation. Inspect before compaction")


def compact(path, config):
    """Verify a full generation before publishing and retiring the previous one."""
    with generation_lock(path):
        previous = current(path)
        replacement = path / f"generation-{uuid4().hex}"
        with Collection(previous, config) as source:
            check_contents(previous)
            before = allocated(previous)
            replacement.mkdir()
            try:
                with Collection(replacement, config) as target:
                    copy_live(source, target)
                with Collection(replacement, config) as check:
                    if check.engine.uncommitted:
                        raise ValueError("Unmapped rows in compacted collection")
                    after = allocated(replacement)
            except BaseException:
                shutil.rmtree(replacement)
                raise
            # After this point a failed directory sync may still have switched
            # the pointer. Never remove either generation on ambiguous failure.
            write_json(path / "current.json", replacement.name)
        shutil.rmtree(previous)
        return {"before_bytes": before, "after_bytes": after,
                "reclaimed_bytes": before - after}
