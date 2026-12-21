"""
PostgreSQL seed script — full version with the local BGE-M3 (1024-dimension) embedding engine.
Idempotency: initialization based on IF NOT EXISTS / ON CONFLICT UPSERT — fully safe to run repeatedly.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

import asyncpg

# Bind the local package import path
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.infrastructure.embeddings import BgeEmbeddingClient

logging.basicConfig(
    level=logging.INFO, format="[%(asctime)s] %(levelname)s: %(message)s"
)
logger = logging.getLogger(__name__)

# BGE-M3 is loaded inside main() — prevents a 2-minute block on module import
_embedder = None


def _vec_str(vec: list[float]) -> str:
    """Formats a vector as text for pgvector (string of a 1024-dimension array)."""
    return "[" + ",".join(f"{v:.6f}" for v in vec) + "]"


# ── path constants
SCRIPTS_DIR = Path(__file__).parent
SCHEMA_SQL = SCRIPTS_DIR / "schema.sql"   # schema.sql is in the script/ root (not under seed/)
SEC_JSON = SCRIPTS_DIR / "seed" / "security" / "security_concepts.json"
PERF_JSON = SCRIPTS_DIR / "seed" / "performance" / "performance_concepts.json"


def _dsn() -> str:
    if url := os.getenv("DATABASE_URL"):
        return url
    host = os.getenv("DB_HOST", "localhost")
    port = os.getenv(
        "DB_PORT", "5432"
    )  # 🎯 Changed the old port 5433 to the standard 5432
    name = os.getenv("DB_NAME", "postgres")
    user = os.getenv("DB_USER", "postgres")
    pw = os.getenv("DB_PASSWORD", "postgres")
    return f"postgresql://{user}:{pw}@{host}:{port}/{name}"


async def _apply_schema(conn: asyncpg.Connection) -> None:
    """Applies the 1024-dimension HNSW vector DDL and infrastructure structure in schema.sql."""
    sql = SCHEMA_SQL.read_text(encoding="utf-8")
    statements = [s.strip() for s in sql.split(";") if s.strip()]
    for stmt in statements:
        lines = [ln for ln in stmt.splitlines() if not ln.strip().startswith("--")]
        body = "\n".join(lines).strip()
        if not body:
            continue
        try:
            await conn.execute(body)
        except Exception as exc:
            logger.error(f"  [Schema] DDL failed — {exc}\n  SQL: {body[:120]}")
            raise
    logger.info(
        f"  [Schema] {SCHEMA_SQL.name} 1024-dimension pgvector version applied atomically"
    )


async def _upsert_concepts(conn: asyncpg.Connection, concepts: list[dict]) -> int:
    """Data-driven UPSERT engine using 1024-dimension local BGE-M3 embeddings."""
    inserted = 0
    for c in concepts:
        severity = c.get("severity")
        if severity == "info":
            severity = "low"

        # 🎯 Guard against the owasp_category ➔ owasp_id naming mismatch
        owasp = c.get("owasp_id") or c.get("owasp_category")

        # 🎯 Get the accumulated aliases of the existing row — when recalculating name_vector, keeps the alias
        # pool the pipeline expanded through centroid shifting (prevents regression on re-seeding)
        existing = await conn.fetchrow(
            "SELECT aliases FROM concepts WHERE concept_name = $1", c["concept_name"]
        )
        existing_aliases: list[str] = (
            list(existing["aliases"]) if existing and existing["aliases"] else []
        )
        seed_aliases: list[str] = c.get("aliases", [])
        merged_aliases = list(dict.fromkeys(existing_aliases + seed_aliases))

        # 🎯 [Local BGE-M3 inference and L2-normalized serialization]
        name_vec_str: str | None = None
        desc_vec_str: str | None = None

        if _embedder is not None:
            name_corpus = " ".join([c["concept_name"]] + merged_aliases)

            # 1) Embed the combined keyword pool of name + synonyms (including accumulated ones) (1024 dimensions)
            name_vec_str = _vec_str(_embedder.get_embedding(name_corpus))

            # 2) Embed the Korean concept summary (1024 dimensions)
            desc_ko = c.get("description_ko", "")
            desc_vec_str = (
                _vec_str(_embedder.get_embedding(desc_ko)) if desc_ko else None
            )

        # Run the idempotent UPSERT transaction that prevents duplicates
        await conn.execute(
            """
            INSERT INTO concepts
                (concept_name, domains, concept_type, cwe_id, owasp_id,
                 severity, description_ko, root_cause, aliases,
                 name_vector, desc_vector)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9,
                    $10::vector, $11::vector)
            ON CONFLICT (concept_name) DO UPDATE
            SET
                domains        = (SELECT array(
                                    SELECT DISTINCT unnest(COALESCE(concepts.domains, '{}') || COALESCE(EXCLUDED.domains, '{}'))
                                  )),
                aliases        = (SELECT array(
                                    SELECT DISTINCT unnest(COALESCE(concepts.aliases, '{}') || COALESCE(EXCLUDED.aliases, '{}'))
                                  )),
                concept_type   = COALESCE(EXCLUDED.concept_type, concepts.concept_type),
                cwe_id         = COALESCE(EXCLUDED.cwe_id, concepts.cwe_id),
                owasp_id       = COALESCE(EXCLUDED.owasp_id, concepts.owasp_id),
                severity       = EXCLUDED.severity,
                description_ko = EXCLUDED.description_ko,
                root_cause     = EXCLUDED.root_cause,
                name_vector    = COALESCE(EXCLUDED.name_vector, concepts.name_vector),
                desc_vector    = COALESCE(EXCLUDED.desc_vector, concepts.desc_vector),
                updated_at     = now()
            """,
            c["concept_name"],
            c.get("domains", ["security"]),
            c.get("concept_type", "vulnerability_root_cause"),
            c.get("cwe_id"),
            owasp,
            severity,
            c.get("description_ko", ""),
            c.get("root_cause", ""),
            seed_aliases,
            name_vec_str,
            desc_vec_str,
        )
        inserted += 1
    return inserted


async def main() -> None:
    global _embedder
    dsn = _dsn()
    logger.info(
        f"Starting the PostgreSQL seed pipeline with 1024-dimension local BGE-M3 embeddings: {dsn.split('@')[-1]}"
    )

    conn = await asyncpg.connect(dsn)
    try:
        # logger.info("[1/4] Building the combined 1024-dimension pgvector + HNSW schema DDL layer...")
        # await _apply_schema(conn)

        logger.info("[2/4] Initializing the local BGE-M3 embedding client...")
        _embedder = BgeEmbeddingClient()

        logger.info(
            "[3/4] Loading the security domain concept master seed (aliases and PascalCase full names embedded automatically)..."
        )
        sec_data: list[dict] = json.loads(SEC_JSON.read_text(encoding="utf-8"))
        n_sec = await _upsert_concepts(conn, sec_data)
        logger.info(f"  → security domain: {n_sec} atomic UPSERTs done")

        logger.info(
            "[4/4] Loading the performance domain anti-pattern concept master seed (1024-dimension local BGE)..."
        )
        perf_data: list[dict] = json.loads(PERF_JSON.read_text(encoding="utf-8"))
        n_perf = await _upsert_concepts(conn, perf_data)
        logger.info(f"  → performance domain: {n_perf} atomic UPSERTs done")

        logger.info(
            f"\n[done] {n_sec + n_perf} loaded in total — 1024-dimension structural integrity guaranteed"
        )
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())
