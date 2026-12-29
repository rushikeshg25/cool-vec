"""Exercise overlapping queries and write barriers without timing assumptions."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
from threading import Barrier, Event

import pytest

from vec_db import Catalog
from vec_db.storage import exact


@pytest.mark.skipif(sqlite3.threadsafety != 3, reason="SQLite requires exclusive connection use")
def test_collection_readers(tmp_path, monkeypatch):
    """Two indexed reads overlap while each sees its own SQL rows."""
    barrier = Barrier(2, timeout=5)
    score = exact.scores

    def overlap(*args):
        barrier.wait()
        return score(*args)

    monkeypatch.setattr(exact, "scores", overlap)
    with Catalog(tmp_path, owner="a").create("docs", dim=2, capacity=4) as docs:
        docs.add_batch([{"vector": [1, i], "metadata": {"tag": i}} for i in range(2)])
        docs.create_metadata_index("tag")

        def query(tag):
            return docs.query([1, 0], where={"tag": tag})[0]["id"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            assert list(pool.map(query, [0, 1] * 20)) == [0, 1] * 20


@pytest.mark.parametrize("action", ["delete", "close", "checkpoint"])
def test_writer_waits_for_search(engine, action, monkeypatch):
    """The read can fetch a second block after an exclusive operation queues."""
    engine.add_batch([[1, 0], [0, 1]])
    waiting = Event()
    condition = engine.lock._changed  # pylint: disable=protected-access
    wait = condition.wait

    def queued(*args):
        waiting.set()
        return wait(*args)

    monkeypatch.setattr(condition, "wait", queued)
    writer = (lambda: engine.delete(0)) if action == "delete" else getattr(engine, action)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with engine.lock.read():
            future = pool.submit(writer)
            assert waiting.wait(5)
            assert engine.exact([1, 0], block_size=1)[0]["id"] == 0
            assert not future.done()
        future.result(timeout=5)
    if action == "delete":
        assert engine.search([1, 0])[0]["id"] == 1
    elif action == "close":
        with pytest.raises(RuntimeError, match="closed"):
            engine.get(0)
    else:
        assert engine.wal.base == engine.wal.sequence


def test_candidate_mutation(engine):
    """Fail an attempted upgrade promptly and release the read on error."""
    engine.add([1, 0])

    def candidates():
        engine.delete(0)
        yield 0

    with pytest.raises(RuntimeError, match="upgrade"):
        engine.exact([1, 0], eligible=candidates())
    assert engine.get(0).tolist() == [1, 0]
    engine.delete(0)


def test_parallel_snapshots(engine):
    """Readers share a single build and safely reuse the native graph."""
    engine.add_batch([[1, 0], [0, 1]])
    barrier = Barrier(4, timeout=5)

    def read(_):
        barrier.wait()
        assert engine.search([1, 0])[0]["id"] == 0
        return engine.pq_snapshot()

    with ThreadPoolExecutor(max_workers=4) as pool:
        snapshots = list(pool.map(read, range(4)))
    assert len(set(map(id, snapshots))) == 1
