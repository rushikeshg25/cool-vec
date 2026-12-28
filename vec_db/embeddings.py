"""Embedding providers for vector generation."""
from itertools import batched
import hashlib
import os
import random
from abc import ABC, abstractmethod
from typing import List, Optional

from google import genai

class EmbeddingProvider(ABC):
    """Base class for all embedding providers."""

    @property
    @abstractmethod
    def identity(self):
        """Return the non-secret, stable vector space description."""

    @abstractmethod
    def embed_text(self, text: str) -> List[float]:
        """Embeds a single piece of text into a vector."""

class SimpleWordEmbedder(EmbeddingProvider):
    """A simple, deterministic embedding provider that generates vectors from text hashes."""

    def __init__(self, dimension: int = 64):
        """Initialize the simple embedder with a specific dimension."""
        self.dimension = dimension

    @property
    def identity(self):
        return {"provider": "demo", "model": "sha256-random-v1",
                "dimension": self.dimension, "normalization": "none"}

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

class GeminiEmbeddingProvider(EmbeddingProvider):
    """Embedding provider using Google's Gemini API via google-genai SDK."""

    def __init__(self, model: str = "gemini-embedding-001", api_key: Optional[str] = None):
        """Initialize the Gemini embedder with API key and model name."""
        self.model = model
        api_key = api_key or os.getenv("GOOGLE_API_KEY")
        if not api_key:
            raise ValueError("GOOGLE_API_KEY not found. Set it in your .env file.")

        self.client = genai.Client(api_key=api_key, http_options={"timeout": 20000})

    @property
    def identity(self):
        return {"provider": "gemini", "model": self.model,
                "dimension": 3072, "normalization": "provider"}

    def embed_text(self, text: str) -> List[float]:
        """Embed text using Gemini API."""
        if not text:
            return []

        result = self.client.models.embed_content(
            model=self.model,
            contents=text,
        )
        return list(result.embeddings[0].values)


    def embed_batch(self, texts):
        """Preserve input order and reject incomplete chunks before publication."""
        rows = []
        for chunk in batched(texts, 32):
            result = self.client.models.embed_content(model=self.model, contents=list(chunk))
            if not result.embeddings or len(result.embeddings) != len(chunk):
                raise ValueError("Incomplete embedding batch")
            rows.extend(list(entry.values) for entry in result.embeddings)
        return rows


def configured_embedder():
    """Select the demo fixture only by explicit opt-in."""
    provider = os.getenv("EMBEDDING_PROVIDER", "gemini")
    if provider == "demo":
        return SimpleWordEmbedder(dimension=3072)
    if provider == "gemini":
        return GeminiEmbeddingProvider()
    raise ValueError("EMBEDDING_PROVIDER must be gemini or demo")
