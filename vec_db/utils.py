import re
from typing import List
from sqlalchemy.orm import Session
from .models import VectorStore, Metadata

def tokenize(text: str) -> List[str]:
    """Simple tokenizer that splits by whitespace and removes special characters."""
    text = text.lower()
    text = re.sub(r'[^a-zA-Z0-9\s]', '', text)
    return text.split()


def get_vec_from_id(id: int, db: Session):
    return db.query(VectorStore).filter(VectorStore.id == id).first()

def get_vec_from_text(text: str, db: Session):
    return db.query(VectorStore).join(Metadata).filter(Metadata.text == text).first()