"""Vector DB package."""
from dotenv import load_dotenv

from .embeddings import GeminiEmbeddingProvider, SimpleWordEmbedder
from .database import db
from .models import User, Metadata
from .types import DistanceMetric
from .distance import get_distance
from .storage import VecDB

load_dotenv()

init_db = db.init_db
get_db = db.get_session

__all__ = [
    "GeminiEmbeddingProvider",
    "SimpleWordEmbedder",
    "init_db",
    "get_db",
    "User",
    "Metadata",
    "DistanceMetric",
    "get_distance",
    "VecDB",
]
