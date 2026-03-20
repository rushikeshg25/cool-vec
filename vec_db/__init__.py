from dotenv import load_dotenv
load_dotenv()

from .embeddings import GeminiEmbeddingProvider, SimpleWordEmbedder
from .utils import tokenize
from .database import db, VectorEntry

# Simplified exports
init_db = db.init_db
get_db = db.get_session

__all__ = [
    "GeminiEmbeddingProvider", 
    "SimpleWordEmbedder", 
    "tokenize", 
    "init_db", 
    "get_db", 
    "VectorEntry",
    "db"
]
