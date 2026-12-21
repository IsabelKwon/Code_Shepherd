"""Stage 6: store & routing (trc_0006).

Stored in:
    PostgreSQL  documents, chunks tables
    pgVector    chunk_embeddings (Ollama bge-m3 1024 dimensions / OpenAI fallback for large documents)
    GCS / Local original file, Markdown file
    Neo4j       Document nodes, Chunk nodes, Entity nodes, MENTIONS relationships

A Neo4j connection failure only leaves a warning and the pipeline continues.

Output:
    state["stored"]        True
    state["storage_paths"] {"original": ..., "markdown": ...}
    state["status"]        "stored" | "stored_partial"
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import TYPE_CHECKING
from uuid import UUID

import aiofiles
import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

try:
    from neo4j import AsyncGraphDatabase
except ImportError:
    AsyncGraphDatabase = None  # type: ignore[assignment,misc]

if TYPE_CHECKING:
    from app.pipeline.models import DocPipelineState
    from app.storage import Storage

logger = logging.getLogger(__name__)

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
EMBEDDING_MODEL = os.getenv("OLLAMA_EMBEDDING_MODEL", "bge-m3")
PGVECTOR_DIMENSION = int(os.getenv("PGVECTOR_DIMENSION", "1024"))
LARGE_DOC_CHUNK_THRESHOLD = int(os.getenv("LARGE_DOC_CHUNK_THRESHOLD", "50"))
OPENAI_EMBEDDING_MODEL = "text-embedding-3-small"

# Limit concurrent Ollama requests (single process — prevents memory overload)
_EMBED_SEM = asyncio.Semaphore(5)
_OPENAI_SEM = asyncio.Semaphore(20)

# ---------------------------------------------------------------------------
# Neo4j driver singleton
# ---------------------------------------------------------------------------

_neo4j_driver = None


def _get_neo4j_driver():
    global _neo4j_driver
    if _neo4j_driver is None:
        uri = os.getenv("NEO4J_URI", "bolt://localhost:7687")
        user = os.getenv("NEO4J_USER", "neo4j")
        password = os.getenv("NEO4J_PASSWORD", "password")
        _neo4j_driver = AsyncGraphDatabase.driver(uri, auth=(user, password))
    return _neo4j_driver


async def _ensure_neo4j_indexes() -> None:
    """Create Neo4j indexes and constraints at app startup.

    For MERGE performance, put a unique constraint (= automatic index) on each label's main identifier.
    IF NOT EXISTS makes it idempotent.
    """
    if AsyncGraphDatabase is None:
        return
    try:
        driver = _get_neo4j_driver()
        constraints = [
            "CREATE CONSTRAINT doc_id_unique IF NOT EXISTS "
            "FOR (d:Document) REQUIRE d.doc_id IS UNIQUE",
            "CREATE CONSTRAINT entity_name_unique IF NOT EXISTS "
            "FOR (e:Entity) REQUIRE e.name IS UNIQUE",
            "CREATE CONSTRAINT category_name_unique IF NOT EXISTS "
            "FOR (c:Category) REQUIRE c.name IS UNIQUE",
            "CREATE INDEX chunk_id_index IF NOT EXISTS "
            "FOR (c:Chunk) ON (c.chunk_id)",
        ]
        async with driver.session() as session:
            for stmt in constraints:
                await session.run(stmt)
        logger.info("Neo4j indexes/constraints checked")
    except Exception as e:
        logger.warning(f"Failed to create Neo4j indexes (ignored): {e}")


# ---------------------------------------------------------------------------
# Create embeddings
# ---------------------------------------------------------------------------

async def _embed_text(text_: str) -> list[float]:
    """Create a text embedding with Ollama bge-m3 (limited to 5 concurrent requests)."""
    async with _EMBED_SEM:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{OLLAMA_BASE_URL}/api/embeddings",
                json={"model": EMBEDDING_MODEL, "prompt": text_},
            )
            response.raise_for_status()
            return response.json()["embedding"]


async def _embed_text_openai(text_: str) -> list[float]:
    """Create an embedding with OpenAI text-embedding-3-small.

    dimensions=1024 keeps the same dimension as bge-m3 → no pgVector schema change needed.
    Used automatically for large documents (child chunks > LARGE_DOC_CHUNK_THRESHOLD).
    """
    from openai import AsyncOpenAI
    async with _OPENAI_SEM:
        client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))
        response = await client.embeddings.create(
            model=OPENAI_EMBEDDING_MODEL,
            input=text_,
            dimensions=PGVECTOR_DIMENSION,
        )
        return response.data[0].embedding


def _select_embed_fn(child_chunk_count: int):
    """Choose the embedding function based on the child chunk count and whether an API KEY is set."""
    openai_key = os.getenv("OPENAI_API_KEY", "")
    if (
        child_chunk_count > LARGE_DOC_CHUNK_THRESHOLD
        and openai_key
        and openai_key != "sk-xxxx"
    ):
        logger.info(
            f"Large document detected ({child_chunk_count} child chunks > {LARGE_DOC_CHUNK_THRESHOLD}) "
            f"— using OpenAI {OPENAI_EMBEDDING_MODEL} (dim={PGVECTOR_DIMENSION})"
        )
        return _embed_text_openai, OPENAI_EMBEDDING_MODEL
    return _embed_text, EMBEDDING_MODEL


# ---------------------------------------------------------------------------
# PostgreSQL storage (SQLAlchemy)
# ---------------------------------------------------------------------------

async def _save_document(
    session: AsyncSession,
    state: "DocPipelineState",
    markdown_path: str,
    original_path: str,
) -> None:
    metadata = state.get("metadata") or {}
    await session.execute(
        text("""
            INSERT INTO documents (
                doc_id, title, source, category, file_type,
                file_path, markdown_path, storage_synced,
                neo4j_synced, upload_status, created_at,
                parser_used, doc_complexity, parsing_time_ms, original_filename,
                quality_score, metadata_score,
                department_id, user_id, permission_level, visibility,
                file_hash
            )
            VALUES (
                :doc_id, :title, :source, :category, :file_type,
                :file_path, :markdown_path, TRUE, FALSE, 'processing', NOW(),
                :parser_used, :doc_complexity, :parsing_time_ms, :original_filename,
                :quality_score, :metadata_score,
                :department_id, :user_id, :permission_level, :visibility,
                :file_hash
            )
            ON CONFLICT (doc_id) DO UPDATE SET
                title             = EXCLUDED.title,
                source            = COALESCE(NULLIF(EXCLUDED.source, 'reprocess'), documents.source),
                category          = EXCLUDED.category,
                file_type         = COALESCE(EXCLUDED.file_type, documents.file_type),
                file_path         = COALESCE(NULLIF(EXCLUDED.file_path, ''), documents.file_path),
                markdown_path     = EXCLUDED.markdown_path,
                storage_synced    = TRUE,
                neo4j_synced      = FALSE,
                parser_used       = COALESCE(EXCLUDED.parser_used, documents.parser_used),
                doc_complexity    = COALESCE(EXCLUDED.doc_complexity, documents.doc_complexity),
                parsing_time_ms   = COALESCE(EXCLUDED.parsing_time_ms, documents.parsing_time_ms),
                original_filename = COALESCE(EXCLUDED.original_filename, documents.original_filename),
                quality_score     = COALESCE(EXCLUDED.quality_score, documents.quality_score),
                metadata_score    = COALESCE(EXCLUDED.metadata_score, documents.metadata_score),
                department_id     = COALESCE(EXCLUDED.department_id, documents.department_id),
                user_id           = COALESCE(EXCLUDED.user_id, documents.user_id),
                permission_level  = EXCLUDED.permission_level,
                visibility        = EXCLUDED.visibility,
                file_hash         = COALESCE(EXCLUDED.file_hash, documents.file_hash)
        """),
        {
            "doc_id": str(state["doc_id"]),
            "title": metadata.get("title") or state.get("original_filename", ""),
            "source": state.get("source", "upload") if state.get("source") in ("notion", "confluence", "upload", "slack") else "upload",
            "category": metadata.get("category", "기타"),
            "file_type": state.get("file_type") or None,
            "file_path": original_path,
            "markdown_path": markdown_path,
            "parser_used": state.get("parser_used"),
            "doc_complexity": state.get("doc_complexity"),
            "parsing_time_ms": state.get("parsing_time_ms"),
            "original_filename": state.get("original_filename"),
            "quality_score": state.get("quality_score"),
            "metadata_score": state.get("metadata_score"),
            "department_id": state.get("department_id"),
            "user_id": state.get("user_id"),
            "permission_level": state.get("permission_level") or "public",
            "visibility": state.get("visibility") or "all",
            "file_hash": state.get("file_hash"),
        },
    )


async def _save_chunks(
    session: AsyncSession,
    chunks: list[dict],
    doc_id: str,
    department_id: str | None = None,
    permission_level: str = "public",
) -> None:
    if not chunks:
        return
    rows = [
        {
            "chunk_id": str(chunk["chunk_id"]),
            "doc_id": doc_id,
            "parent_chunk_id": str(chunk["parent_chunk_id"]) if chunk.get("parent_chunk_id") else None,
            "chunk_type": chunk["chunk_type"],
            "content": chunk["content"],
            "token_count": chunk["token_count"],
            "page_number": chunk.get("page_number"),
            "section_header": chunk.get("section_header"),
            "chunk_index": chunk.get("chunk_index"),
            "department_id": department_id,
            "permission_level": permission_level,
        }
        for chunk in chunks
    ]
    await session.execute(
        text("""
            INSERT INTO chunks
                (chunk_id, doc_id, parent_chunk_id, chunk_type, content,
                 token_count, page_number, section_header, chunk_index,
                 department_id, permission_level)
            VALUES
                (:chunk_id, :doc_id, :parent_chunk_id, :chunk_type, :content,
                 :token_count, :page_number, :section_header, :chunk_index,
                 :department_id, :permission_level)
            ON CONFLICT (chunk_id) DO NOTHING
        """),
        rows,
    )


async def _precompute_embeddings(
    chunks: list[dict],
) -> tuple[list[tuple[dict, list[float]]], str]:
    """Collect child chunk embeddings in bulk.

    Automatically picks Ollama (small) or OpenAI (large) by chunk count.
    Must be called before the DB transaction starts — so HTTP latency does not hold the transaction.

    Returns:
        (embedding rows, model_name_used)
    """
    child_chunks = [c for c in chunks if c["chunk_type"] == "child"]
    if not child_chunks:
        return [], EMBEDDING_MODEL

    embed_fn, model_name = _select_embed_fn(len(child_chunks))

    results = await asyncio.gather(
        *[embed_fn(c["content"]) for c in child_chunks],
        return_exceptions=True,
    )

    rows: list[tuple[dict, list[float]]] = []
    for chunk, result in zip(child_chunks, results):
        if isinstance(result, Exception):
            logger.warning(f"Embedding failed (chunk={chunk['chunk_id']}): {result}")
            continue
        embedding: list[float] = result
        if len(embedding) != PGVECTOR_DIMENSION:
            raise RuntimeError(
                f"Embedding dimension mismatch: got {len(embedding)}, expected {PGVECTOR_DIMENSION}"
            )
        rows.append((chunk, embedding))

    if child_chunks and not rows:
        raise RuntimeError("No embeddings were saved for child chunks")

    logger.info(f"Embeddings precomputed: {len(rows)}/{len(child_chunks)} (model={model_name})")
    return rows, model_name


async def _insert_embedding_rows(
    session: AsyncSession,
    rows: list[tuple[dict, list[float]]],
    metadata: dict,
    model_name: str = EMBEDDING_MODEL,
    doc_id: str | None = None,
) -> None:
    """INSERT precomputed embeddings into pgVector (no HTTP calls — only for use inside a transaction)."""
    if not rows:
        return
    embed_rows = [
        {
            "chunk_id": str(chunk["chunk_id"]),
            "embedding": json.dumps(embedding),
            "model_name": model_name,
            "content": chunk["content"],
            "metadata": json.dumps(
                {
                    "category": metadata.get("category", "기타"),
                    "team": metadata.get("team"),
                    "tags": metadata.get("tags", []),
                    "section_header": chunk.get("section_header"),
                    "page_image_path": (
                        f"images/{doc_id}/page_{chunk['page_number']}.png"
                        if doc_id and chunk.get("page_number") is not None
                        else None
                    ),
                },
                ensure_ascii=False,
            ),
        }
        for chunk, embedding in rows
    ]
    await session.execute(
        text("""
            INSERT INTO chunk_embeddings (chunk_id, embedding, model_name, content, metadata)
            VALUES (:chunk_id, CAST(:embedding AS vector), :model_name, :content, CAST(:metadata AS jsonb))
            ON CONFLICT (chunk_id) DO UPDATE SET
                embedding = EXCLUDED.embedding,
                content   = EXCLUDED.content
        """),
        embed_rows,
    )


# ---------------------------------------------------------------------------
# Neo4j storage
# ---------------------------------------------------------------------------

async def _save_page_images(
    doc_id: str,
    page_images: list[dict] | None,
    storage: "Storage",
) -> list[str]:
    """Save page images to Storage and return the list of paths.

    Storage path: images/{doc_id}/page_{page_number}.png

    Returns:
        List of saved GCS paths (empty list if page_images=None or [])
    """
    if not page_images:
        return []

    paths: list[str] = []
    for item in page_images:
        page_num = item["page_number"]
        image_bytes = item["image_bytes"]
        path = f"images/{doc_id}/page_{page_num}.png"
        await storage.save(path, image_bytes)
        paths.append(path)

    logger.info(
        f"{len(paths)} page images saved",
        extra={"doc_id": doc_id},
    )
    return paths


async def _save_to_neo4j(state: "DocPipelineState") -> bool:
    """Store the Document node, Chunk nodes, Entity nodes and MENTIONS relationships in Neo4j.

    Connection failures only leave a warning and are ignored.
    """
    if AsyncGraphDatabase is None:
        logger.warning("The neo4j package is not installed, so saving to Neo4j is skipped.")
        return False

    metadata = state.get("metadata") or {}
    chunks = state.get("chunks") or []
    entities = state.get("neo4j_entities") or []
    relations = state.get("neo4j_relations") or []
    doc_id = state["doc_id"]

    try:
        driver = _get_neo4j_driver()
        async with driver.session() as neo_session:
            category = metadata.get("category", "기타")
            await neo_session.run(
                "MERGE (d:Document {doc_id: $doc_id}) "
                "SET d.title = $title, d.category = $category "
                "WITH d "
                "MERGE (cat:Category {name: $category}) "
                "MERGE (d)-[:BELONGS_TO]->(cat)",
                doc_id=doc_id,
                title=metadata.get("title", ""),
                category=category,
            )
            for chunk in chunks:
                await neo_session.run(
                    "MERGE (c:Chunk {chunk_id: $chunk_id}) "
                    "SET c.chunk_type = $chunk_type, c.section = $section "
                    "WITH c MATCH (d:Document {doc_id: $doc_id}) "
                    "MERGE (d)-[:HAS_CHUNK]->(c)",
                    chunk_id=chunk["chunk_id"],
                    chunk_type=chunk["chunk_type"],
                    section=chunk.get("section_header", ""),
                    doc_id=doc_id,
                )
            for entity in entities:
                await neo_session.run(
                    "MERGE (e:Entity {name: $name}) SET e.type = $type, e.description = $desc",
                    name=entity.get("name", "").strip(),
                    type=entity.get("type", "Concept"),
                    desc=entity.get("description", ""),
                )
            for rel in relations:
                await neo_session.run(
                    "MATCH (c:Chunk {chunk_id: $chunk_id}) "
                    "MATCH (e:Entity {name: $entity_name}) "
                    "MERGE (c)-[:MENTIONS]->(e)",
                    chunk_id=rel["from_chunk_id"],
                    entity_name=rel["entity_name"],
                )
            # P2: connect Document → Entity directly (removes 2-hop queries)
            for entity in entities:
                await neo_session.run(
                    "MATCH (d:Document {doc_id: $doc_id}) "
                    "MATCH (e:Entity {name: $entity_name}) "
                    "MERGE (d)-[:COVERS]->(e)",
                    doc_id=doc_id,
                    entity_name=entity.get("name", "").strip(),
                )
            # P3: connect Documents sharing a common Entity with SHARES_ENTITY
            if entities:
                await neo_session.run(
                    "MATCH (d1:Document {doc_id: $doc_id})-[:COVERS]->(e:Entity)"
                    "<-[:COVERS]-(d2:Document) "
                    "WHERE d1 <> d2 "
                    "MERGE (d1)-[:SHARES_ENTITY {via: e.name}]->(d2)",
                    doc_id=doc_id,
                )
        logger.info("Saved to Neo4j", extra={"doc_id": doc_id})
        return True
    except Exception as e:
        logger.warning(f"Saving to Neo4j failed (the pipeline continues): {e}", extra={"doc_id": doc_id})
        return False


# ---------------------------------------------------------------------------
# Stage 6 node function
# ---------------------------------------------------------------------------

async def stage6_store(
    state: "DocPipelineState",
    db_session_factory: async_sessionmaker[AsyncSession],
    storage: "Storage",
) -> dict:
    """LangGraph node: store to PostgreSQL + pgVector + Storage + Neo4j."""
    doc_id = state["doc_id"]
    chunks = state.get("chunks") or []
    metadata = state.get("metadata") or {}

    logger.info("Stage 6 started", extra={"doc_id": doc_id})

    # --- 1. Copy the original file to storage ---
    file_path = state.get("file_path") or ""
    original_filename = state.get("original_filename") or "file"
    original_path = f"originals/{doc_id}/{original_filename}"

    if file_path:
        try:
            async with aiofiles.open(file_path, "rb") as f:
                content = await f.read()
            await storage.save(original_path, content)
        except Exception as e:
            logger.error(f"Failed to save the original file: {e}", extra={"doc_id": doc_id})
            return {
                "stored": False,
                "status": "failed",
                "error": f"Stage6 원본 저장 실패: {e}",
                "current_stage": "stage6_store",
            }
    else:
        existing_paths = state.get("storage_paths") or {}
        original_path = existing_paths.get("original", original_path)
        logger.info("Reprocessing — skipping saving the original file", extra={"doc_id": doc_id})

    markdown_path = state.get("markdown_storage_path", f"markdown/{doc_id}/raw.md")

    # --- 2. Precompute embeddings (before the transaction — Ollama/OpenAI HTTP calls) ---
    try:
        embedding_rows, embed_model = await _precompute_embeddings(chunks)
    except RuntimeError as e:
        logger.error(f"Embedding precomputation failed — DB save aborted: {e}", extra={"doc_id": doc_id})
        return {
            "stored": False,
            "status": "failed",
            "error": f"Stage6 임베딩 실패: {e}",
            "current_stage": "stage6_store",
        }

    # --- 3. Store in PostgreSQL (transaction — pure DB INSERTs only) ---
    try:
        async with db_session_factory() as session:
            async with session.begin():
                await _save_document(session, state, markdown_path, original_path)
                await _save_chunks(
                    session, chunks, doc_id,
                    department_id=state.get("department_id"),
                    permission_level=state.get("permission_level") or "public",
                )
                await _insert_embedding_rows(session, embedding_rows, metadata, embed_model, doc_id=doc_id)
    except Exception as e:
        logger.error(f"Saving to PostgreSQL failed: {e}", extra={"doc_id": doc_id})
        return {
            "stored": False,
            "status": "failed",
            "error": f"Stage6 DB 저장 실패: {e}",
            "current_stage": "stage6_store",
        }

    # --- 4. Save page images to GCS (skipped if already saved in stage1) ---
    page_image_paths: list[str] = state.get("page_image_paths") or []
    if not page_image_paths:
        page_images = state.get("page_images")
        if page_images:
            try:
                page_image_paths = await _save_page_images(doc_id, page_images, storage)
            except Exception as e:
                logger.warning(f"Failed to save page images (ignored): {e}", extra={"doc_id": doc_id})

    # --- 5. Store in Neo4j (pipeline continues on failure) ---
    neo4j_ok = await _save_to_neo4j(state)

    async with db_session_factory() as session:
        await session.execute(
            text("UPDATE documents SET neo4j_synced = :val WHERE doc_id = :doc_id"),
            {"val": neo4j_ok, "doc_id": doc_id},
        )
        await session.commit()

    final_status = "stored" if neo4j_ok else "stored_partial"
    if not neo4j_ok:
        logger.warning("Saving to Neo4j failed — treated as stored_partial", extra={"doc_id": doc_id})

    logger.info(
        f"Stage 6 done (status={final_status}, page_images={len(page_image_paths)})",
        extra={"doc_id": doc_id},
    )
    return {
        "stored": True,
        "neo4j_stored": neo4j_ok,
        "storage_paths": {
            "original": original_path,
            "markdown": markdown_path,
            "page_images": page_image_paths,
        },
        "status": final_status,
        "current_stage": "stage6_store",
    }
