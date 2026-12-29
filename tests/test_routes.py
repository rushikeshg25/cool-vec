"""Route contracts with real SQL metadata and an isolated vector store."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from api.routers import vec
from vec_db import DistanceMetric, Metadata, User
from vec_db.database import Base
from vec_db.models import Dataset


@pytest.fixture(name="records")
def sample_records(engine):
    """The nearest other row belongs to a different user."""
    sql = create_engine("sqlite://")
    Base.metadata.create_all(sql)
    with Session(sql) as session:
        session.add(Dataset(id=1, dataset_id=engine.wal.binding["id"]))
        alice, bob = [User(username=name, hashed_password="fixture") for name in ("a", "b")]
        session.add_all([alice, bob])
        session.flush()
        for owner, row in [(alice, [1, 0]), (bob, [1, 0]), (alice, [0, 1])]:
            idx = engine.add(row)
            session.add(Metadata(user_id=owner.id, vec_id=idx, text=str(idx)))
        session.commit()
        yield SimpleNamespace(user=alice, db=session, store=engine)
    sql.dispose()


def test_ownership(records):
    """Check both operands and select eligible neighbors before limiting k."""
    args = (records.user, records.db, records.store)
    for pair in [(0, 1), (1, 0), (0, 99)]:
        with pytest.raises(HTTPException) as error:
            vec.calculate_distance(*pair, *args)
        assert error.value.status_code == 404
    assert vec.calculate_distance(0, 2, *args)["distance"] == 1
    with pytest.raises(HTTPException) as error:
        vec.get_k_similar_vectors(1, 1, *args)
    assert error.value.status_code == 404
    for k in (1, 5):
        matches = vec.get_k_similar_vectors(0, k, *args)
        assert matches == [{"id": 2, "text": "2", "distance": 1.0}]


def test_delete(records, tmp_path):
    """Removed records stay unavailable across reopen."""
    from vec_db import VecDB  # pylint: disable=import-outside-toplevel
    args = (records.user, records.db, records.store)
    vec.remove_vector(2, *args)
    with pytest.raises(HTTPException) as error:
        vec.remove_vector(2, *args)
    assert error.value.status_code == 404
    assert not vec.get_k_similar_vectors(0, 2, *args)
    records.store.close()
    reopened = VecDB(tmp_path, 2, 16)
    with pytest.raises(IndexError):
        reopened.get(2)
    with pytest.raises(IndexError):
        reopened.get_batch([0, 2])
    for search in (reopened.search, reopened.exact):
        assert {row["id"] for row in search([0, 1])} == {0, 1}
    reopened.close()


@pytest.mark.parametrize("stage", ["graph", "snapshot", "commit", "response"])
def test_insert_failure(records, monkeypatch, stage):
    """A failed request cannot expose a slot without committed metadata."""
    store, session = records.store, records.db
    commit = session.commit

    def fail(*_args):
        if stage == "response":
            commit()
        raise OSError("injected")

    if stage == "graph":
        monkeypatch.setattr(store.hnsw, "add", fail)
    elif stage == "snapshot":
        store.checkpoint_every = 1
        monkeypatch.setattr(store.hnsw, "save", fail)
    else:
        monkeypatch.setattr(session, "commit", fail)
    embedder = SimpleNamespace(embed_text=lambda _: [1, 1])
    with pytest.raises(OSError):
        vec.add_vector(vec.VecAddRequest(text="test"), records.user, session, store, embedder)
    committed = {row.vec_id for row in session.query(Metadata)}
    assert (3 in committed) == (stage == "response")
    assert store.stats()["quarantined"] == int(stage != "response")
    assert {m["id"] for m in store.exact([1, 1])} == committed


def test_reconciliation(records):
    """An interrupted write without SQL metadata is excluded on startup."""
    records.store.add([1, 1])
    vec.reconcile(records.db, records.store)
    assert {m["id"] for m in records.store.search([1, 1])} == {0, 1, 2}


def test_query(records):
    """Filter before top-k and never embed a supplied vector."""
    args = (records.user, records.db, records.store,
            SimpleNamespace(embed_text=lambda _text: [1, 0]))
    request = vec.SearchRequest
    assert vec.query_vectors(request(vector=[1, 0], ids=[1, 2], k=1, fields=["text"]),
                             *args) == [{"text": "2"}]
    assert vec.query_vectors(request(text="x", max_distance=0, fields=["id"]),
                             *args) == [{"id": 0}]
    for prefix in ("1", "%", "absent"):
        assert vec.query_vectors(request(text="x", text_prefix=prefix), *args) == []
    with pytest.raises(ValueError):
        request(text="x", vector=[1, 0])
    with pytest.raises(HTTPException):
        vec.query_vectors(request(vector=[0]), *args)
    vec.remove_vector(0, *args[:3])
    assert vec.query_vectors(request(text="x", ids=[0]), *args) == []
    assert records.store.count == 3


def test_batch_service(records):
    """Use one ordered application response for a batch."""
    req = vec.BatchRequest(items=[{"text": "red"}, {"text": "blue"}])
    embedder = SimpleNamespace(embed_text=lambda _: [0, 1])
    result = vec.add_batch(req, records.user, records.db, records.store, embedder)
    assert result["ids"] == [3, 4]
    rows = records.db.query(Metadata).filter(Metadata.vec_id >= 3).order_by(Metadata.vec_id)
    assert [row.text for row in rows] == ["red", "blue"]


def test_provider_connection(engine, tmp_path):
    """Even a pool of one has a connection available during provider work."""
    sql = create_engine("sqlite:///" + str(tmp_path / "test.db"), pool_size=1,
                        max_overflow=0, pool_timeout=0.2)
    Base.metadata.create_all(sql)
    calls = []

    def batch(texts):
        with Session(sql) as other:
            assert other.query(User).count() == 1
        calls.append(texts)
        return [[1, 0]]

    with Session(sql) as session:
        user = User(username="a", hashed_password="fixture")
        session.add(user)
        session.commit()
        provider = SimpleNamespace(embed_batch=batch)
        req = vec.BatchRequest(items=[{"text": "a"}, {"text": "b"}])
        with pytest.raises(HTTPException) as error:
            vec.add_batch(req, user, session, engine, provider)
        assert error.value.status_code == 502
        assert calls == [["a", "b"]] and not engine.count
        engine.add_batch([[1, 0]]*15)
        with pytest.raises(RuntimeError):
            vec.add_batch(req, user, session, engine, provider)
        assert len(calls) == 1
    sql.dispose()


def test_approximate_ownership(records):
    """The graph path excludes global neighbors and the reference itself."""
    args = (records.user, records.db, records.store)
    assert vec.get_k_similar_vectors(0, 1, *args, approximate=True)[0]["id"] == 2
    req = vec.SearchRequest(approximate=True, vector=[1, 0], ids=[1, 2])
    assert [r["id"] for r in vec.query_vectors(req, *args)] == [2]


def test_lost_insert(records, monkeypatch):
    """A retry after a lost response cannot duplicate or resurrect a row."""
    session = records.db
    original = session.commit

    def lost():
        original()
        raise OSError("response lost")

    def add(text="a"):
        return vec.add_vector(vec.VecAddRequest(text=text), records.user, session, records.store,
                              SimpleNamespace(embed_text=lambda _: [1, 0]), idempotency_key="k")

    with monkeypatch.context() as patch:
        patch.setattr(session, "commit", lost)
        with pytest.raises(OSError):
            add()
    assert add()["id"] == 3
    with pytest.raises(HTTPException) as error:
        add("b")
    assert error.value.status_code == 409
    vec.remove_vector(3, records.user, session, records.store)
    assert add()["id"] == 3 and records.store.count == 4
    assert 3 in records.store.deleted
    req = vec.BatchRequest(items=[{"text": "one"}, {"text": "two"}])
    for user, expected in [(records.user, [4, 5]), (session.get(User, 2), [6, 7])]:
        for _ in range(2):
            result = vec.add_batch(req, user, session, records.store,
                                   SimpleNamespace(embed_text=lambda _: [0, 1]),
                                   idempotency_key="k")
            assert result["ids"] == expected


def test_concurrent_retries(engine, tmp_path):
    """Only one of two overlapping requests allocates a row."""
    sql = create_engine("sqlite:///" + str(tmp_path / "retry.db"))
    Base.metadata.create_all(sql)
    with Session(sql) as db:
        db.add(User(id=1, username="a", hashed_password="fixture"))
        db.commit()
    barrier = Barrier(2, timeout=5)

    def slow(_text):
        barrier.wait()
        return [1, 0]

    def insert(_index):
        with Session(sql) as session:
            return vec.add_vector(vec.VecAddRequest(text="a"), session.get(User, 1),
                                  session, engine, SimpleNamespace(embed_text=slow),
                                  idempotency_key="same")

    with ThreadPoolExecutor(2) as pool:
        assert [row["id"] for row in pool.map(insert, range(2))] == [0, 0]
    assert engine.count == 1
    sql.dispose()


def test_score_override(records):
    """A request override respects ownership, thresholds and the next request's default."""
    args = (records.user, records.db, records.store)
    metric = DistanceMetric.MANHATTAN
    assert vec.calculate_distance(0, 2, *args, metric=metric)["distance"] == 2
    assert vec.get_k_similar_vectors(0, 1, *args, metric=metric, approximate=True) == [
        {"id": 2, "text": "2", "distance": 2}]
    query = vec.SearchRequest(vector=[1, 0], metric="manhattan", max_distance=1)
    assert [row["id"] for row in vec.query_vectors(query, *args)] == [0]
    assert vec.calculate_distance(0, 2, *args)["distance"] == 1


def test_weight_override(records):
    """Respect per-query weights on every scoring route."""
    args = (records.user, records.db, records.store)
    opts = {"metric": DistanceMetric.WEIGHTED_EUCLIDEAN, "weights": [0, 4]}
    assert vec.calculate_distance(0, 2, *args, **opts)["distance"] == 2
    assert vec.get_k_similar_vectors(0, 1, *args, **opts)[0]["distance"] == 2
    req = vec.SearchRequest(vector=[1, 0], **opts, approximate=True)
    assert [m["distance"] for m in vec.query_vectors(req, *args)] == [0, 2]
    with pytest.raises(HTTPException):
        vec.query_vectors(vec.SearchRequest(text="ice", weights=[1]), *args)


def test_ivf_query(records):
    """Even a single eligible owner row must be found by broadening probes."""
    args = (records.user, records.db, records.store)
    request = vec.SearchRequest(vector=[1, 0], strategy="ivf_flat", ids=[1, 2], nprobe=1)
    assert vec.query_vectors(request, *args) == [{"id": 2, "distance": 1, "text": "2"}]
    auto = vec.SearchRequest(vector=[1, 0], strategy="ivf_flat", ids=[1, 2], nprobe="auto")
    assert vec.query_vectors(auto, *args) == [{"id": 2, "distance": 1, "text": "2"}]
    for kwargs in ({"strategy": "ivf_flat", "approximate": True}, {"nprobe": 2},
                   {"nprobe": "auto"}, {"strategy": "ivf_flat", "nprobe": True},
                   {"strategy": "ivf_flat", "nprobe": "1"}):
        with pytest.raises(ValueError):
            vec.SearchRequest(vector=[1, 0], **kwargs)


def test_pq_query(records):
    """A hidden exact match must never displace the allowed neighbor."""
    args = (records.user, records.db, records.store)
    req = vec.SearchRequest(strategy="pq", vector=[1, 0], ids=[1, 2], rerank=1, k=1)
    assert vec.query_vectors(req, *args) == [{"id": 2, "distance": 1, "text": "2"}]
    with pytest.raises(ValueError):
        vec.SearchRequest(strategy="exact", vector=[1, 0], rerank=2)
