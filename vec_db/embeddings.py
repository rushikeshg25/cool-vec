"""Embedding providers for vector generation."""
import hashlib
import os
import random
from abc import ABC, abstractmethod
from typing import List, Optional

from google import genai

class EmbeddingProvider(ABC):  # pylint: disable=too-few-public-methods
    """Base class for all embedding providers."""

    @abstractmethod
    def embed_text(self, text: str) -> List[float]:
        """Embeds a single piece of text into a vector."""

class SimpleWordEmbedder(EmbeddingProvider):  # pylint: disable=too-few-public-methods
    """A simple, deterministic embedding provider that generates vectors from text hashes."""

    def __init__(self, dimension: int = 64):
        """Initialize the simple embedder with a specific dimension."""
        self.dimension = dimension

    def _get_deterministic_vector(self, text: str) -> List[float]:
        """Generate a deterministic pseudo-random vector based on text hash."""
        seed_hash = hashlib.sha256(text.encode()).digest()
        seed = int.from_bytes(seed_hash[:4], "big")
        rng = random.Random(seed)
        return [rng.uniform(-1, 1) for _ in range(self.dimension)]

    def embed_text(self, text: str) -> List[float]:
        """Embed text into a deterministic vector."""
        if not text:
            return [0.0] * self.dimension
        return self._get_deterministic_vector(text)

class GeminiEmbeddingProvider(EmbeddingProvider):  # pylint: disable=too-few-public-methods
    """Embedding provider using Google's Gemini API via google-genai SDK."""

    def __init__(self, model: str = "gemini-embedding-001", api_key: Optional[str] = None):
        """Initialize the Gemini embedder with API key and model name."""
        self.model = model
        api_key = api_key or os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise ValueError("GOOGLE_API_KEY not found. Set it in your .env file.")

        self.client = genai.Client(api_key=api_key)

    def embed_text(self, text: str) -> List[float]:
        """Embed text using Gemini API."""
        if not text:
            return []

        result = self.client.models.embed_content(
            model=self.model,
            contents=text,
        )
        return list(result.embeddings[0].values)
