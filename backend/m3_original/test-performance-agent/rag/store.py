"""convention_embeddings table — DDL + ensure (risk 2: keep the schema in one module).

Table definition shared by storing (load_conventions) and searching (retriever).
The dimension comes from config.settings.EMBED_DIM (=BGE-M3 1024), so it always matches the embedder.
Idempotent (IF NOT EXISTS), so it is safe to re-run. ensure takes an injected conn (test isolation).
"""
from __future__ import annotations

from config import settings

CONVENTION_DDL = f"""
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS convention_embeddings (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    doc_title  text NOT NULL,
    source_url text NOT NULL DEFAULT '',
    content    text NOT NULL,
    embedding  vector({settings.EMBED_DIM}) NOT NULL
);
"""


def ensure_convention_table(conn) -> None:
    """Creates convention_embeddings if it does not exist (including the extension, idempotent). conn is injected."""
    with conn.cursor() as cur:
        cur.execute(CONVENTION_DDL)


def to_vector_literal(vec: list[float]) -> str:
    """pgvector literal '[0.1,0.2,...]' (for %s::vector casting without an adapter).

    Shared by storing (load_conventions) and searching (retriever) — single source for the format.
    """
    return "[" + ",".join(str(float(x)) for x in vec) + "]"
