"""Type definitions and enums for the vector database."""
from enum import Enum

class DistanceMetric(Enum):
    """Supported distance metrics for vector similarity search."""
    EUCLIDEAN = "euclidean"
    DOT_PRODUCT = "dot_product"
    COSINE = "cosine"
    MANHATTAN = "manhattan"
    WEIGHTED_EUCLIDEAN = "weighted_euclidean"
