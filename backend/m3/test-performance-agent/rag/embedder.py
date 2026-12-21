"""BGE-M3 embedding — single source shared by storing and searching (absolute rule, risk 1).

Both the loading script (load_conventions) and the retriever use only this embed().
To change the model, edit only here (+config.settings.EMBED_MODEL) → storing and searching can never mismatch.

The model is loaded lazily (cached once). Tests monkeypatch _get_model to
stay isolated without the real model (about 2GB).
"""
from __future__ import annotations

from config import settings

_model = None  # Lazy load cache


def _model_ctor(name: str, local_files_only: bool):
    """Real SentenceTransformer constructor (injectable — for test isolation)."""
    from sentence_transformers import SentenceTransformer  # noqa: PLC0415

    return SentenceTransformer(name, local_files_only=local_files_only)


def _load_model(ctor=_model_ctor):
    """Offline if cached, otherwise the first download.

    First tries local_files_only=True → if the model is cached, it loads without network
    access (prevents downloading the whole repo unnecessarily and stalling). If it fails because it is not cached,
    falls back to local_files_only=False to allow the first download.
    """
    try:
        return ctor(settings.EMBED_MODEL, local_files_only=True)
    except Exception:
        return ctor(settings.EMBED_MODEL, local_files_only=False)


def _get_model():
    """Lazily loads the BGE-M3 model (once). Monkeypatched in tests."""
    global _model
    if _model is None:
        _model = _load_model()
    return _model


def embed(texts: list[str]) -> list[list[float]]:
    """Embeds texts with BGE-M3 → list of vectors (list[float]) with EMBED_DIM dimensions.

    Single entry point shared by storing and searching (absolute rule). Empty input → empty list (model not loaded).
    normalize_embeddings=True → unit vectors suited to cosine search.
    """
    if not texts:
        return []
    model = _get_model()
    vectors = model.encode(texts, normalize_embeddings=True)
    return [[float(x) for x in v] for v in vectors]
