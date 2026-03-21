from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload
from typing import List
from vec_db import get_db, VectorStore, Metadata, GeminiEmbeddingProvider, SimpleWordEmbedder, tokenize, DistanceMetric
from vec_db.utils import get_vec_from_id
from vec_db.distance import get_distance
from ..auth import get_current_user
from pydantic import BaseModel
import os
import heapq

router = APIRouter(prefix="/vec", tags=["vec"])

class VecAddRequest(BaseModel):
    text: str

@router.post("/add")
def add_vector(req: VecAddRequest, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    api_key = os.getenv("GOOGLE_API_KEY")
    embedder = GeminiEmbeddingProvider() if api_key else SimpleWordEmbedder(dimension=8)
    
    try:
        vec = embedder.embed_text(req.text)
        vector_entry = VectorStore(user_id=current_user.id, vector_value=vec)
        db.add(vector_entry)
        db.commit()
        db.refresh(vector_entry)
        
        metadata_entry = Metadata(vector_id=vector_entry.id, text=req.text)
        db.add(metadata_entry)
        db.commit()
        
        return {"id": vector_entry.id, "message": "Vector added successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.delete("/{vec_id}")
def remove_vector(vec_id: int, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    vector = db.query(VectorStore).filter(VectorStore.id == vec_id, VectorStore.user_id == current_user.id).first()
    if not vector:
        raise HTTPException(status_code=404, detail="Vector not found or unauthorized")
    
    db.delete(vector)
    db.commit()
    return {"message": "Vector deleted successfully"}

@router.post("/distance")
def calculate_distance(id1: int, id2: int, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    v1 = get_vec_from_id(id1, db)
    v2 = get_vec_from_id(id2, db)

    if not v1 or not v2:
        raise HTTPException(status_code=404, detail="Vector not found")

    metric = current_user.distance_algo or DistanceMetric.COSINE
    distance = get_distance(v1.vector_value, v2.vector_value, metric)
    return {"distance": distance}

@router.post("/similarity")
def get_k_similar_vectors(
    vec_id: int,
    k: int = Query(default=5, ge=1, le=100),
    current_user=Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_vectors = (
        db.query(VectorStore)
        .options(joinedload(VectorStore.metadata_entries))
        .filter(VectorStore.user_id == current_user.id)
        .all()
    )

    target = None
    for v in user_vectors:
        if v.id == vec_id:
            target = v
            break

    if not target:
        raise HTTPException(status_code=500, detail="Vector not found or unauthorized")

    metric = current_user.distance_algo or DistanceMetric.COSINE
    target_vec = target.vector_value

    # Compute distances and use a heap for efficient top-k selection
    scored = []
    for v in user_vectors:
        if v.id == target.id:
            continue
        dist = get_distance(target_vec, v.vector_value, metric)
        heapq.heappush(scored, (dist, v.id, v))

    top_k = heapq.nsmallest(k, scored)

    return [
        {
            "id": v.id,
            "distance": round(dist, 6),
            "text": v.metadata_entries[0].text if v.metadata_entries else None,
        }
        for dist, _, v in top_k
    ]