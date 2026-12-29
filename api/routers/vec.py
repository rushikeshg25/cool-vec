"""Routers for vector operations."""
import hashlib
import json
from typing import Annotated, Literal

from fastapi import APIRouter, Header, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session
from vec_db import get_db, Metadata, DistanceMetric, get_distance
from vec_db.storage import VecDB
from vec_db.models import Dataset, Receipt, User
from ..auth import get_current_user

router = APIRouter(prefix="/vec", tags=["vec"])

QueryWeights = Annotated[list[Annotated[float, Field(ge=0, allow_inf_nan=False)]] | None,
                         Query(min_length=1, max_length=65536)]


class VecAddRequest(BaseModel):
    """Schema for adding a vector."""
    text: str = Field(min_length=1, max_length=32768, pattern=r"\S")

def get_vec_db(request: Request) -> VecDB:
    """Dependency to get the VecDB instance from app state."""
    if request.app.state.vec_db.closed:
        raise HTTPException(status_code=503, detail="Vector store unavailable")
    return request.app.state.vec_db

def get_embedder(request: Request):
    """Dependency to get the embedder instance from app state."""
    return request.app.state.embedder

def reconcile(db, vdb):
    """SQL is the visibility authority for a service-owned data directory."""
    with vdb.lock:
        if db.query(Dataset.dataset_id).scalar() != vdb.wal.binding["id"]:
            raise RuntimeError("Vector dataset mismatch")
        committed = [row.vec_id for row in db.query(Metadata.vec_id)]
        ids = set(committed)
        if len(ids) != len(committed) or any(i < 0 or i >= vdb.count for i in ids):
            raise RuntimeError("Inconsistent metadata IDs. Check the database and storage path")
        if ids.intersection(vdb.deleted):
            raise RuntimeError("Metadata refers to deleted rows")
        vdb.quarantine(set(range(vdb.count)).difference(ids, vdb.deleted))


def recover(db, vdb):
    """Resolve ambiguous commits by reading SQL again, or fail closed."""
    try:
        db.rollback()
        if not vdb.closed:
            reconcile(db, vdb)
    except Exception:
        vdb.close()
        raise


def embed(embedder, texts):
    """Finish all provider work before entering a writer transaction."""
    try:
        if len(texts) > 1 and hasattr(embedder, "embed_batch"):
            vectors = embedder.embed_batch(texts)
        else:
            vectors = [embedder.embed_text(text) for text in texts]
        if len(vectors) != len(texts):
            raise ValueError("Incomplete batch")
        return vectors
    except Exception as exc:
        raise HTTPException(502, "Embedding provider failed") from exc


def require_user(db, user_id):
    """Recheck after embedding in case the account disappeared."""
    if db.get(User, user_id, populate_existing=True) is None:
        raise HTTPException(401, "Account unavailable")


Key = Annotated[str | None, Header(min_length=1, max_length=128, pattern=r"^[!-~]+$")]


def replay(db, receipt):
    """Return a previous success even if its rows were subsequently removed."""
    if receipt is None:
        return None
    saved = db.get(Receipt, (receipt.user_id, receipt.operation, receipt.key))
    if saved is None:
        return None
    if saved.fingerprint != receipt.fingerprint:
        raise HTTPException(409, "Idempotency key already used for a different request")
    return json.loads(saved.result)


def insert(  # pylint: disable=too-many-arguments,too-many-positional-arguments
    req, user_id, db, vdb, embedder, key
):
    """Check retries both before expensive work and at the serialized commit."""
    single = isinstance(req, VecAddRequest)
    texts = [req.text] if single else [item.text for item in req.items]
    receipt = None
    if key:
        digest = hashlib.sha256(json.dumps(texts).encode()).hexdigest()
        receipt = Receipt(user_id=user_id, operation="add" if single else "batch",
                          key=key, fingerprint=digest)
    with vdb.lock:
        if previous := replay(db, receipt):
            return previous
        db.rollback()
        vdb.check_capacity(len(texts))
    vectors = embed(embedder, texts)
    require_user(db, user_id)
    with vdb.lock:
        if previous := replay(db, receipt):
            return previous
        try:
            ids = [vdb.add(vectors[0])] if single else vdb.add_batch(vectors)
            db.add_all([Metadata(user_id=user_id, vec_id=i, text=t)
                        for i, t in zip(ids, texts)])
            result = ({"id": ids[0], "message": "Vector added successfully"}
                      if single else {"ids": ids})
            if receipt is not None:
                receipt.result = json.dumps(result)
                db.add(receipt)
            db.commit()
            return result
        except Exception as exc:
            recover(db, vdb)
            if isinstance(exc, ValueError):
                raise HTTPException(422, "Invalid embedding") from exc
            raise


@router.post("/add")
def add_vector(  # pylint: disable=too-many-arguments
    req: VecAddRequest,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
    vdb: VecDB = Depends(get_vec_db),
    embedder=Depends(get_embedder),
    *, idempotency_key: Key = None,
):
    """Insert one vector with optional retry protection."""
    return insert(req, current_user.id, db, vdb, embedder, idempotency_key)


@router.delete("/{vec_id}")
def remove_vector(
    vec_id: int,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
    vdb: VecDB = Depends(get_vec_db),
):
    """Remove a vector and its metadata."""
    meta = db.query(Metadata).filter(
        Metadata.vec_id == vec_id,
        Metadata.user_id == current_user.id,
    ).first()
    if not meta:
        raise HTTPException(status_code=404, detail="Vector not found or unauthorized")

    with vdb.lock:
        try:
            vdb.get(vec_id)
        except IndexError as exc:
            raise HTTPException(status_code=404, detail="Vector not found") from exc
        try:
            db.delete(meta)
            db.commit()
            vdb.delete(vec_id)
        except Exception:
            recover(db, vdb)
            raise
    return {"message": "Vector deleted successfully"}

def owned(db, user_id, *ids):
    """Require ownership before reading any physical row."""
    rows = db.query(Metadata.vec_id).filter(
        Metadata.vec_id.in_(ids), Metadata.user_id == user_id
    ).all()
    if {row.vec_id for row in rows} != set(ids):
        raise HTTPException(status_code=404, detail="Vector not found")


@router.post("/distance")
def calculate_distance(  # pylint: disable=too-many-arguments
    id1: int,
    id2: int,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
    vdb: VecDB = Depends(get_vec_db),
    *, metric: DistanceMetric | None = None, weights: QueryWeights = None,
):
    """Calculate the distance between two vector IDs."""
    try:
        owned(db, current_user.id, id1, id2)
        v1 = vdb.get(id1)
        v2 = vdb.get(id2)
    except IndexError as exc:
        raise HTTPException(status_code=404, detail="Vector not found") from exc

    metric = metric or current_user.distance_algo or DistanceMetric.COSINE
    try:
        distance = get_distance(v1, v2, metric, weights=weights)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"distance": distance}

@router.post("/similarity")
def get_k_similar_vectors(  # pylint: disable=too-many-arguments
    vec_id: int,
    k: int = Query(default=5, ge=1, le=100),
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
    vdb: VecDB = Depends(get_vec_db),
    *, approximate: bool = False, metric: DistanceMetric | None = None,
    weights: QueryWeights = None,
):
    """Find k most similar vectors to a given vector ID."""
    owned(db, current_user.id, vec_id)
    candidates = db.query(Metadata.vec_id).filter(
        Metadata.user_id == current_user.id
    ).distinct().yield_per(512)
    try:
        rank = vdb.filtered_search if approximate else vdb.exact
        results = rank(vdb.get(vec_id), k, (r.vec_id for r in candidates if r.vec_id != vec_id),
                       metric=metric or current_user.distance_algo, weights=weights)
    except IndexError as exc:
        raise HTTPException(status_code=404, detail="Vector not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    # Enrich with text from metadata
    vec_ids = [r["id"] for r in results]
    metas = db.query(Metadata).filter(
        Metadata.vec_id.in_(vec_ids),
        Metadata.user_id == current_user.id,
    ).all()
    text_map = {m.vec_id: m.text for m in metas}

    return [
        {
            "id": r["id"],
            "distance": round(r["distance"], 6),
            "text": text_map.get(r["id"]),
        }
        for r in results if r["id"] in text_map
    ]

class SearchRequest(BaseModel, extra="forbid"):
    """Exactly one query source and optional owner-scoped predicates."""
    approximate: bool = False
    strategy: Literal["exact", "hnsw", "ivf_flat", "pq"] | None = None
    rerank: int | None = Field(default=None, strict=True, ge=1, le=64)
    nprobe: Annotated[int, Field(strict=True, ge=1, le=16)] | Literal["auto"] | None = None
    metric: DistanceMetric | None = None
    weights: list[Annotated[float, Field(strict=True, ge=0, allow_inf_nan=False)]] | None = Field(
        default=None, min_length=1, max_length=65536)
    vector: list[float] | None = Field(default=None, min_length=1, max_length=65536)
    text: str | None = Field(default=None, min_length=1, max_length=32768, pattern=r"\S")
    k: int = Field(default=5, ge=1, le=100, strict=True)
    ids: list[int] | None = Field(default=None, max_length=1000)
    text_prefix: str | None = Field(default=None, max_length=1024)
    max_distance: float | None = Field(default=None, allow_inf_nan=False)
    fields: list[Literal["id", "distance", "text"]] = Field(
        default=["id", "distance", "text"], min_length=1, max_length=3
    )

    @model_validator(mode="after")
    def one_source(self):
        """Reject ambiguous requests before calling the provider."""
        if (self.vector is None) == (self.text is None):
            raise ValueError("Provide exactly one of text or vector")
        if self.approximate and self.strategy not in (None, "hnsw"):
            raise ValueError("Choose either strategy or the approximate shortcut")
        if self.rerank is not None and self.strategy != "pq":
            raise ValueError("rerank applies only to PQ")
        if self.nprobe is not None and self.strategy != "ivf_flat":
            raise ValueError("nprobe applies only to IVF-Flat")
        return self

    def rank(self, store, query, candidates, metric):
        """Apply the authenticated caller's eligible IDs to every strategy."""
        if self.strategy == "pq":
            return store.pq_search(query, self.k, candidates, metric=metric,
                                   rerank=self.rerank or 4)
        if self.strategy == "ivf_flat":
            return store.ivf_search(query, self.k, candidates, metric=metric,
                                    nprobe=self.nprobe or 2)
        rank = store.filtered_search if self.approximate or self.strategy == "hnsw" else store.exact
        return rank(query, self.k, candidates, metric=metric, weights=self.weights)


@router.post("/query")
def query_vectors(
    req: SearchRequest,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
    vdb: VecDB = Depends(get_vec_db),
    embedder=Depends(get_embedder),
):
    """Search eligible records without inserting the query."""
    user_id = current_user.id
    metric = req.metric or current_user.distance_algo or DistanceMetric.COSINE
    if req.strategy in ("ivf_flat", "pq") and (
        req.weights is not None or metric not in (DistanceMetric.EUCLIDEAN, DistanceMetric.COSINE)
    ):
        raise HTTPException(422, "IVF-Flat and PQ require unweighted Euclidean or cosine distance")
    if req.weights is not None and (
        metric not in (DistanceMetric.EUCLIDEAN, DistanceMetric.WEIGHTED_EUCLIDEAN)
        or len(req.weights) != vdb.dim or not any(req.weights)
    ):
        raise HTTPException(422, "Expected one weight per dimension for Euclidean distance")
    query = req.vector
    if query is None:
        db.rollback()
        query, = embed(embedder, [req.text])
    eligible = db.query(Metadata).filter(Metadata.user_id == user_id)
    if req.ids is not None:
        eligible = eligible.filter(Metadata.vec_id.in_(req.ids))
    if req.text_prefix is not None:
        eligible = eligible.filter(Metadata.text.startswith(req.text_prefix, autoescape=True))
    candidates = eligible.with_entities(Metadata.vec_id).yield_per(512)
    try:
        matches = req.rank(vdb, query, (row.vec_id for row in candidates), metric)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid query vector") from exc
    selected = {m["id"]: m for m in matches
                if req.max_distance is None or m["distance"] <= req.max_distance}
    texts = {m.vec_id: m.text for m in eligible.filter(Metadata.vec_id.in_(selected.keys()))}
    return [{field: (texts[idx] if field == "text" else row[field]) for field in req.fields}
            for idx, row in selected.items() if idx in texts]


class BatchRequest(BaseModel, extra="forbid"):
    """A bounded list of texts, each assigned a fresh numeric ID."""
    items: list[VecAddRequest] = Field(min_length=1, max_length=128)


@router.post("/batch")
def add_batch(  # pylint: disable=too-many-arguments
    req: BatchRequest,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
    vdb: VecDB = Depends(get_vec_db),
    embedder=Depends(get_embedder),
    *, idempotency_key: Key = None,
):
    """Insert a batch with optional retry protection."""
    return insert(req, current_user.id, db, vdb, embedder, idempotency_key)
