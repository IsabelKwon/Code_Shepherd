"""B1 — rag/embedder.py TDD (BGE-M3 shared embedder, absolute rule, risk 1).

Both storing (load_conventions) and searching (retriever) use only this embed().
Isolated tests without the real model (BGE-M3 ~2GB): monkeypatches _get_model.
"""
from rag import embedder


class _FakeModel:
    """Stand-in for the sentence-transformers model — imitates only the encode call."""

    def __init__(self, dim: int = 1024):
        self.dim = dim
        self.calls: list = []

    def encode(self, texts, normalize_embeddings=False):
        self.calls.append((list(texts), normalize_embeddings))
        return [[0.1] * self.dim for _ in texts]


# ─── 1) one vector per text ───────────────────────────────────────────────────
def test_embed_returns_one_vector_per_text(monkeypatch):
    fake = _FakeModel()
    monkeypatch.setattr(embedder, "_get_model", lambda: fake)
    out = embedder.embed(["a", "b", "c"])
    assert len(out) == 3


# ─── 2) dimension 1024 + float ────────────────────────────────────────────────
def test_embed_dimension_is_1024(monkeypatch):
    fake = _FakeModel(dim=1024)
    monkeypatch.setattr(embedder, "_get_model", lambda: fake)
    out = embedder.embed(["hello"])
    assert len(out[0]) == 1024
    assert all(isinstance(x, float) for x in out[0])


# ─── 3) empty input → empty result, the model is not even loaded ──────────────
def test_embed_empty_input_no_model_load(monkeypatch):
    called = {"n": 0}

    def _boom():
        called["n"] += 1
        raise AssertionError("the model must not be loaded for empty input")

    monkeypatch.setattr(embedder, "_get_model", _boom)
    assert embedder.embed([]) == []
    assert called["n"] == 0


# ─── 4) called with normalize=True, texts passed unchanged ────────────────────
def test_embed_normalizes_and_passes_texts(monkeypatch):
    fake = _FakeModel()
    monkeypatch.setattr(embedder, "_get_model", lambda: fake)
    embedder.embed(["x"])
    texts, normalize = fake.calls[0]
    assert texts == ["x"]
    assert normalize is True


# ─── 5) model/dimension settings (single source that keeps storing=searching) ─
def test_embed_model_settings():
    from config import settings
    assert settings.EMBED_MODEL == "BAAI/bge-m3"
    assert settings.EMBED_DIM == 1024


# ─── 6) offline safeguard: offline if cached, download otherwise ──────────────
def test_load_model_uses_cache_offline_first():
    """Cache hit → only tries local_files_only=True (no download, prevents stalls)."""
    calls = []

    def ctor(name, local_files_only):
        calls.append(local_files_only)
        return "MODEL_CACHED"

    m = embedder._load_model(ctor)
    assert m == "MODEL_CACHED"
    assert calls == [True]


def test_load_model_falls_back_to_download_when_no_cache():
    """No cache (offline fails) → falls back to downloading (local_files_only=False)."""
    calls = []

    def ctor(name, local_files_only):
        calls.append(local_files_only)
        if local_files_only:
            raise OSError("not cached")
        return "MODEL_DOWNLOADED"

    m = embedder._load_model(ctor)
    assert m == "MODEL_DOWNLOADED"
    assert calls == [True, False]
