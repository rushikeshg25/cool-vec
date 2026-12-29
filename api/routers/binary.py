"""Owner-scoped packed vectors, independent of the text embedding provider."""
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from vec_db import BinaryMetric, get_db
from vec_db.binary import nearest, pack, unpack
from vec_db.models import BinaryRow
from ..auth import get_current_user

router = APIRouter(prefix="/vec/binary", tags=["binary"])


class Bits(BaseModel, extra="forbid"):
    """One unambiguous sequence of integer bits."""
    vector: list[Annotated[int, Field(strict=True, ge=0, le=1)]] = Field(
        min_length=1, max_length=65536)


class BitQuery(Bits):
    """Exact search of all owned rows with the same bit width."""
    metric: BinaryMetric = BinaryMetric.HAMMING
    k: int = Field(default=5, ge=1, le=100, strict=True)


@router.post("")
def insert(payload: Bits, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Store the packed vector and return its opaque ID."""
    idx = uuid4().hex
    dim = len(payload.vector)
    db.add(BinaryRow(id=idx, user_id=user.id, dim=dim, data=pack(payload.vector, dim)))
    db.commit()
    return {"id": idx}


@router.post("/query")
def search(payload: BitQuery, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Restrict the scan before selecting the nearest k."""
    dim = len(payload.vector)
    rows = db.query(BinaryRow.id, BinaryRow.data).filter_by(
        user_id=user.id, dim=dim).yield_per(256)
    return nearest(pack(payload.vector, dim), rows, payload.k, payload.metric)


@router.get("/{idx}")
def read(idx: str, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Unpack a single owned record."""
    row = db.query(BinaryRow).filter_by(id=idx, user_id=user.id).one_or_none()
    if row is None:
        raise HTTPException(404, "Binary vector not found")
    return {"id": idx, "vector": unpack(row.data, row.dim)}


@router.delete("/{idx}")
def delete(idx: str, user=Depends(get_current_user), db: Session = Depends(get_db)):
    """Remove only the requested owned record."""
    if not db.query(BinaryRow).filter_by(id=idx, user_id=user.id).delete():
        raise HTTPException(404, "Binary vector not found")
    db.commit()
    return {"id": idx}
