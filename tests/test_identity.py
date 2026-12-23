"""Embedding identity fixtures need no external provider."""
import pytest

from vec_db import SimpleWordEmbedder, VecDB
from vec_db.embeddings import configured_embedder


def test_identity(tmp_path, monkeypatch):
    """Changing providers requires a fresh collection."""
    monkeypatch.delenv("EMBEDDING_PROVIDER", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(ValueError):
        configured_embedder()
    monkeypatch.setenv("EMBEDDING_PROVIDER", "demo")
    demo = configured_embedder()
    assert isinstance(demo, SimpleWordEmbedder)
    database = VecDB(tmp_path, capacity=4, identity=demo.identity)
    database.add(demo.embed_text("test"))
    database.close()
    other = {**demo.identity, "provider": "different"}
    with pytest.raises(ValueError, match="identity"):
        VecDB(tmp_path, capacity=4, identity=other)
    reopened = VecDB(tmp_path, capacity=4, identity=demo.identity)
    assert reopened.count == 1
    reopened.close()


def test_unknown_legacy(engine, tmp_path):
    """Never infer provenance from matching dimensions."""
    engine.add([1, 0])
    engine.close()
    with pytest.raises(ValueError, match="identity"):
        VecDB(tmp_path, 2, 16, identity=SimpleWordEmbedder(2).identity)
