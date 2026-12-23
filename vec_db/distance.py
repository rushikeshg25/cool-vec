"""Distance calculation utilities."""
import math
from typing import List
from .types import DistanceMetric

def dot(a: List[float], b: List[float]) -> float:
    """Calculate the dot product of two vectors."""
    return sum(x * y for x, y in zip(a, b))

def norm(a: List[float]) -> float:
    """Calculate the Euclidean norm of a vector."""
    return math.sqrt(sum(x * x for x in a))

def get_distance(vec1: List[float], vec2: List[float], metric: DistanceMetric) -> float:
    """Calculate the distance between two vectors using the specified metric."""
    if len(vec1) == 0 or len(vec1) != len(vec2):
        raise ValueError("Distance requires equal nonempty dimensions")
    if not all(math.isfinite(x) for row in (vec1, vec2) for x in row):
        raise ValueError("Distance requires finite components")
    match metric:
        case DistanceMetric.COSINE:
            d = dot(vec1, vec2)
            n = norm(vec1) * norm(vec2)
            if not n:
                raise ValueError("Cosine distance requires nonzero vectors")
            return 1 - d / n
        case DistanceMetric.EUCLIDEAN:
            return math.sqrt(sum((a - b) ** 2 for a, b in zip(vec1, vec2)))
        case DistanceMetric.DOT_PRODUCT:
            return -dot(vec1, vec2)
        case _:
            raise ValueError(f"Unknown distance metric: {metric}")
