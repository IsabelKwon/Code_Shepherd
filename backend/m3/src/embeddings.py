"""Single entry point for embeddings — provider switch (.env) + disk cache (shared by ingestion and retrieve).

Integration invariant: bge-m3 (ollama, 1024d) by default, openai text-embedding-3-small (1536d) as the fallback.
Switch environments with .env only — EMBEDDING_PROVIDER, OLLAMA_BASE_URL (Docker=host.docker.internal).

Cache key: sha256(model name + text) → separated per model automatically (1024d/1536d cannot mix).
Dimension check: immediate RuntimeError if it differs from the provider's expected dimension (prevents silent index corruption).
Does not fall back automatically if ollama fails — if the index and query providers differ, search
silently becomes meaningless, so it tells the user to set EMBEDDING_PROVIDER=openai + make reindex explicitly.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
from openai import OpenAI

from src import config

_openai: OpenAI | None = None


def _get_openai() -> OpenAI:
    global _openai
    if _openai is None:
        _openai = OpenAI()
    return _openai


def _active_model(provider: str | None = None) -> str:
    p = provider or config.EMBEDDING_PROVIDER
    return config.OLLAMA_EMBED_MODEL if p == "ollama" else config.EMBEDDING_MODEL


def _cache_path(model: str, text: str) -> Path:
    key = hashlib.sha256(f"{model}\n{text}".encode()).hexdigest()
    return Path(config.EMBED_CACHE_DIR) / f"{key}.json"


def _embed_ollama(texts: list[str]) -> list[list[float]]:
    try:
        resp = httpx.post(
            f"{config.OLLAMA_BASE_URL}/api/embed",
            json={"model": config.OLLAMA_EMBED_MODEL, "input": texts},
            timeout=120,
        )
        resp.raise_for_status()
    except Exception as exc:
        raise RuntimeError(
            f"ollama embedding failed ({type(exc).__name__}) — base_url={config.OLLAMA_BASE_URL}. "
            "Fallback: set EMBEDDING_PROVIDER=openai in .env, then make reindex"
        ) from exc
    return resp.json()["embeddings"]


def _embed_openai(texts: list[str]) -> list[list[float]]:
    resp = _get_openai().embeddings.create(model=config.EMBEDDING_MODEL, input=texts)
    return [d.embedding for d in resp.data]


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Batch of texts → vectors (cache first; the provider is called only for uncached texts)."""
    provider = config.EMBEDDING_PROVIDER
    model = _active_model(provider)
    expected_dims = config.EMBEDDING_DIMS.get(provider)

    cache_dir = Path(config.EMBED_CACHE_DIR)
    cache_dir.mkdir(parents=True, exist_ok=True)

    results: list[list[float] | None] = [None] * len(texts)
    pending: list[int] = []
    for i, text in enumerate(texts):
        cached = _cache_path(model, text)
        if cached.exists():
            results[i] = json.loads(cached.read_text(encoding="utf-8"))
        else:
            pending.append(i)

    if pending:
        batch = [texts[i] for i in pending]
        vecs = _embed_ollama(batch) if provider == "ollama" else _embed_openai(batch)
        for pos, idx in enumerate(pending):
            vec = vecs[pos]
            if expected_dims and len(vec) != expected_dims:
                raise RuntimeError(
                    f"Embedding dimension mismatch: provider={provider} model={model} "
                    f"expected {expected_dims}d, got {len(vec)}d — check the model settings"
                )
            _cache_path(model, texts[idx]).write_text(json.dumps(vec), encoding="utf-8")
            results[idx] = vec

    print(f"[embed] provider={provider} model={model} "
          f"total={len(texts)} cache_hit={len(texts) - len(pending)}")
    return results  # type: ignore[return-value]
