"""In-house convention search (plan B ① search) — query embed + pgvector cosine search.

Plan A (delegating to the Dev1 KMS API) was dropped. Dev3 does it directly:
  issue message (risk 4) → shared embedder.embed (risk 1) → pgvector cosine → top-k.

Same signature and return type as plan A → augment, llm_refiner and R8 are unchanged.
Hallucination prevention (risk, honesty, design doc §4.3):
  - no DB connection (POSTGRES_URL not set) / model failure / exception → empty list
  - removes results with score (=1-cosine distance) < RAG_SCORE_MIN
"""
from __future__ import annotations

import persist
from config import settings
from rag import embedder, store

_SEARCH_SQL = (
    "SELECT content, doc_title, source_url, "
    "1 - (embedding <=> %s::vector) AS score "
    "FROM convention_embeddings "
    "ORDER BY embedding <=> %s::vector LIMIT %s"
)


def _connect():
    """GCP Postgres connection (POSTGRES_URL). None if missing. Monkeypatched in tests."""
    url = persist._pg_url()
    if not url:
        return None
    import psycopg2  # noqa: PLC0415

    return psycopg2.connect(url, connect_timeout=10)


def search_convention(query_text: str, top_k: int = 3) -> list[dict]:
    """The whole issue message (risk 4) → BGE-M3 embedding → pgvector cosine search.

    Returns: [{content, doc_title, source_url, score}, ...] (empty list if there are none).
    """
    conn = None
    try:
        conn = _connect()
        if conn is None:
            return []  # DB not configured → standard fallback (hallucination prevention)
        vec = embedder.embed([query_text])  # Same embedder as storing (risk 1)
        if not vec:
            return []
        qlit = store.to_vector_literal(vec[0])
        with conn.cursor() as cur:
            cur.execute(_SEARCH_SQL, (qlit, qlit, top_k))
            rows = cur.fetchall()
    except Exception:
        return []  # Model/DB failure → empty result (never makes up documents)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    results = [
        {"content": c, "doc_title": t, "source_url": u, "score": float(s)}
        for (c, t, u, s) in rows
    ]
    return [r for r in results if r["score"] >= settings.RAG_SCORE_MIN]
