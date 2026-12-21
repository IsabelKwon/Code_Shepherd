"""
Graph Sync Agent — cleans the previous document version out of 4 stores on replace

PG:      delete chunks, chunk_embeddings, agent_traces, documents
Neo4j:   delete the Document node + connected relationships
GCS:     delete every file under images/{old_doc_id}/
"""
from __future__ import annotations

import logging
import os

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


async def sync_old_document_version(
    old_doc_id: str,
    session: AsyncSession,
    delete_gcs: bool = True,
    delete_neo4j: bool = True,
) -> None:
    """
    Delete the previous version's document data from the 4 stores in one go.

    Order:
      1. PG — chunks and chunk_embeddings by FK cascade, agent_traces, documents
      2. Neo4j — Document node + connected entity relationships
      3. GCS — images/{old_doc_id}/ images
    """
    # PG: thanks to the FK cascade, deleting documents also deletes chunks and chunk_embeddings.
    # agent_traces is deleted directly because of its separate FK structure.
    await session.execute(
        text("DELETE FROM agent_traces WHERE doc_id = :doc_id"),
        {"doc_id": old_doc_id},
    )
    await session.execute(
        text("DELETE FROM documents WHERE doc_id = :doc_id"),
        {"doc_id": old_doc_id},
    )
    await session.commit()
    logger.info(f"[GraphSync] PG delete done: doc_id={old_doc_id}")

    if delete_neo4j:
        await _delete_neo4j_document(old_doc_id)

    if delete_gcs:
        await _delete_gcs_files(old_doc_id)


async def _delete_neo4j_document(doc_id: str) -> None:
    """Delete the Document node, Chunk nodes and all connected relationships from Neo4j."""
    neo4j_uri = os.getenv("NEO4J_URI", "bolt://host.docker.internal:7687")
    neo4j_user = os.getenv("NEO4J_USER", "neo4j")
    neo4j_password = os.getenv("NEO4J_PASSWORD", "password")

    try:
        from neo4j import AsyncGraphDatabase
    except ImportError:
        logger.warning("[GraphSync] neo4j package not installed — skipping the Neo4j delete.")
        return

    driver = AsyncGraphDatabase.driver(neo4j_uri, auth=(neo4j_user, neo4j_password))
    try:
        async with driver.session() as neo_session:
            # Delete Chunk nodes + relationships first (prevents orphans)
            await neo_session.run(
                """
                MATCH (d:Document {doc_id: $doc_id})-[:HAS_CHUNK]->(c:Chunk)
                OPTIONAL MATCH (c)-[cr]-()
                DELETE cr, c
                """,
                doc_id=doc_id,
            )
            # Delete the Document node + remaining relationships
            await neo_session.run(
                """
                MATCH (d:Document {doc_id: $doc_id})
                OPTIONAL MATCH (d)-[r]-()
                DELETE r, d
                """,
                doc_id=doc_id,
            )
        logger.info(f"[GraphSync] Neo4j delete done: doc_id={doc_id}")
    except Exception as e:
        logger.error(f"[GraphSync] Neo4j delete failed doc_id={doc_id}: {e}")
    finally:
        await driver.close()


async def _delete_gcs_files(doc_id: str) -> None:
    """Delete all files related to the document (originals/ markdown/ images/) from GCS."""
    from app.routes.kms_routes import _get_storage

    try:
        storage = _get_storage()
        prefixes = [
            f"originals/{doc_id}/",
            f"markdown/{doc_id}/",
            f"images/{doc_id}/",
        ]
        total = 0
        for prefix in prefixes:
            paths = await storage.list_prefix(prefix)
            for path in paths:
                try:
                    await storage.delete(path)
                    total += 1
                except Exception as e:
                    logger.warning(f"[GraphSync] GCS file delete failed {path}: {e}")
        logger.info(f"[GraphSync] GCS delete done: {total} files, doc_id={doc_id}")
    except Exception as e:
        logger.error(f"[GraphSync] GCS delete failed doc_id={doc_id}: {e}")
