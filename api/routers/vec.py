from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from typing import List
from vec_db import get_db, VectorStore, Metadata, GeminiEmbeddingProvider, SimpleWordEmbedder, tokenize
from ..auth import get_current_user
from pydantic import BaseModel
import os

router = APIRouter(prefix="/vec", tags=["vec"])

class VecAddRequest(BaseModel):
    text: str

@router.post("/add")
def add_vector(req: VecAddRequest, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    # Setup embedder (can be optimized by injecting as a dependency)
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
    # Check if vector belongs to the user
    vector = db.query(VectorStore).filter(VectorStore.id == vec_id, VectorStore.user_id == current_user.id).first()
    if not vector:
        raise HTTPException(status_code=404, detail="Vector not found or unauthorized")
    
    db.delete(vector)
    db.commit()
    return {"message": "Vector deleted successfully"}

@router.post("/distance")
def calculate_distance(text1: str, text2: str, current_user=Depends(get_current_user)):
    # This is a simple placeholder for distance calculation
    # We will need the actual math logic from Step 3 of the info.md
    return {"message": "Distance calculation logic coming soon", "user": current_user.username}
