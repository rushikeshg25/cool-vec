"""Embedded engine with lazy compatibility exports for the HTTP service."""
from importlib import import_module
from typing import TYPE_CHECKING

from .binary import BinaryDB, BinaryMetric, binary_distance
from .types import DistanceMetric
from .distance import get_distance
from .storage import VecDB
from .catalog import Catalog


def __getattr__(name):
    """Import optional service dependencies only when a caller requests them."""
    if name in {"GeminiEmbeddingProvider", "SimpleWordEmbedder"}:
        return getattr(import_module(".embeddings", __name__), name)
    if name in {"User", "Metadata"}:
        return getattr(import_module(".models", __name__), name)
    if name in {"db", "get_db", "init_db"}:
        import_module(".models", __name__)  # Register tables for the init_db shortcut.
        database = import_module(".database", __name__).db
        return {"db": database, "init_db": database.init_db, "get_db": database.get_session}[name]
    raise AttributeError(name)


if TYPE_CHECKING:
    from .database import db
    from .embeddings import GeminiEmbeddingProvider, SimpleWordEmbedder
    from .models import Metadata, User
    get_db = db.get_session
    init_db = db.init_db
