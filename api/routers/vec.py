"""Routers for vector operations."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from vec_db import get_db, Metadata, DistanceMetric, get_distance
from vec_db.storage import VecDB
from ..auth import get_current_user

router = APIRouter(prefix="/vec", tags=["vec"])

class VecAddRequest(BaseModel):
    """Schema for adding a vector."""
    text: str = Field(min_length=1, max_length=32768, pattern=r"\S")

def get_vec_db(request: Request) -> VecDB:
    """Dependency to get the VecDB instance from app state."""
    return request.app.state.vec_db

def get_embedder(request: Request):
    """Dependency to get the embedder instance from app state."""
    return request.app.state.embedder

def reconcile(db, vdb):
    """SQL is the visibility authority for a service-owned data directory."""
    with vdb.lock:
        committed = [row.vec_id for row in db.query(Metadata.vec_id)]
        ids = set(committed)
        if len(ids) != len(committed) or any(i < 0 or i >= vdb.count for i in ids):
            raise RuntimeError("Inconsistent metadata IDs. Check the database and storage path")
        if ids.intersection(vdb.deleted):
            raise RuntimeError("Metadata refers to deleted rows")
        vdb.uncommitted = set(range(vdb.count)).difference(ids, vdb.deleted)


def recover(db, vdb):
    """Resolve ambiguous commits by reading SQL again, or fail closed."""
    try:
        db.rollback()
        reconcile(db, vdb)
    except Exception:
        vdb.close()
        raise


@router.post("/add")
def add_vector(
    req: VecAddRequest,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
    vdb: VecDB = Depends(get_vec_db),
    embedder=Depends(get_embedder),
):
    """Embed and add a new vector."""
    vec = embedder.embed_text(req.text)
    with vdb.lock:
        try:
            vec_id = vdb.add(vec)
            db.add(Metadata(user_id=current_user.id, vec_id=vec_id, text=req.text))
            db.commit()
        except Exception as exc:
            recover(db, vdb)
            if isinstance(exc, ValueError):
                raise HTTPException(status_code=422, detail="Invalid embedding") from exc
            raise

    return {"id": vec_id, "message": "Vector added successfully"}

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
def calculate_distance(
    id1: int,
    id2: int,
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
    vdb: VecDB = Depends(get_vec_db),
):
    """Calculate the distance between two vector IDs."""
    try:
        owned(db, current_user.id, id1, id2)
        v1 = vdb.get(id1)
        v2 = vdb.get(id2)
    except IndexError as exc:
        raise HTTPException(status_code=404, detail="Vector not found") from exc

    metric = current_user.distance_algo or DistanceMetric.COSINE
    try:
        distance = get_distance(v1.tolist(), v2.tolist(), metric)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"distance": distance}

@router.post("/similarity")
def get_k_similar_vectors(
    vec_id: int,
    k: int = Query(default=5, ge=1, le=100),
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
    vdb: VecDB = Depends(get_vec_db),
):
    """Find k most similar vectors to a given vector ID."""
    owned(db, current_user.id, vec_id)
    candidates = db.query(Metadata.vec_id).filter(
        Metadata.user_id == current_user.id
    ).distinct().yield_per(512)
    try:
        results = vdb.exact(vdb.get(vec_id), k, (row.vec_id for row in candidates),
                            exclude=vec_id, metric=current_user.distance_algo)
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
