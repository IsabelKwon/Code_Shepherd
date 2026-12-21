"""
P1-P4 — Neo4j graph DB performance/accuracy improvement tests

P1: Indexes/constraints — Neo4j indexes and unique constraints must be created at app startup
P2: COVERS relationship — a Document must reference an Entity directly (removes 2-hop)
P3: SHARES_ENTITY relationship — Documents with the same Entity must be connected
P4: Entity name normalization — leading/trailing whitespace must be removed
"""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest

STAGE6_FILE = Path(__file__).parent.parent / "app" / "pipeline" / "stage6_store.py"
MAIN_FILE = Path(__file__).parent.parent / "app" / "main.py"


# ─── P1: Indexes/constraints ────────────────────────────────────────────────

def test_stage6_has_ensure_indexes_function():
    """The _ensure_neo4j_indexes function must be defined in stage6_store.py."""
    source = STAGE6_FILE.read_text(encoding="utf-8")
    assert "_ensure_neo4j_indexes" in source, (
        "stage6_store.py has no _ensure_neo4j_indexes function. "
        "Logic to create Neo4j indexes/constraints must be added."
    )


def test_stage6_indexes_cover_required_labels():
    """Document, Entity, Category and Chunk must all have an index/constraint."""
    source = STAGE6_FILE.read_text(encoding="utf-8")
    for label in ("Document", "Entity", "Category", "Chunk"):
        assert label in source.split("_ensure_neo4j_indexes")[1][:2000], (
            f"_ensure_neo4j_indexes has no index/constraint for the {label} label."
        )


def test_main_lifespan_calls_ensure_indexes():
    """The main.py lifespan must call _ensure_neo4j_indexes."""
    source = MAIN_FILE.read_text(encoding="utf-8")
    assert "_ensure_neo4j_indexes" in source or "ensure_neo4j_indexes" in source, (
        "the main.py lifespan does not call _ensure_neo4j_indexes."
    )


# ─── P2: Document → Entity COVERS relationship ────────────────────────────

def test_stage6_has_covers_relationship():
    """stage6_store.py must contain a COVERS relationship MERGE query."""
    source = STAGE6_FILE.read_text(encoding="utf-8")
    assert "COVERS" in source, (
        "stage6_store.py has no COVERS relationship. "
        "A direct Document → Entity connection must be added."
    )


@pytest.mark.asyncio
async def test_save_to_neo4j_creates_covers_relationship():
    """_save_to_neo4j must create the Document-COVERS-Entity relationship."""
    from app.pipeline.stage6_store import _save_to_neo4j

    run_calls: list[str] = []

    mock_session = AsyncMock()
    mock_session.run = AsyncMock(side_effect=lambda q, **kw: run_calls.append(q))
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=False)

    mock_driver = MagicMock()
    mock_driver.session = MagicMock(return_value=mock_session)

    state = {
        "doc_id": "doc-test-001",
        "metadata": {"title": "테스트 문서", "category": "코딩컨벤션"},
        "chunks": [],
        "neo4j_entities": [{"name": "Python", "type": "Technology", "description": ""}],
        "neo4j_relations": [
            {"from_chunk_id": "chunk-001", "entity_name": "Python", "relation_type": "MENTIONS"}
        ],
    }

    with patch("app.pipeline.stage6_store._get_neo4j_driver", return_value=mock_driver):
        await _save_to_neo4j(state)

    covers_queries = [q for q in run_calls if "COVERS" in q]
    assert len(covers_queries) >= 1, (
        f"The COVERS relationship MERGE query was not executed. Executed queries: {run_calls}"
    )


# ─── P3: SHARES_ENTITY relationship between Documents ─────────────────────

def test_stage6_has_shares_entity_relationship():
    """stage6_store.py must contain a query that creates SHARES_ENTITY relationships."""
    source = STAGE6_FILE.read_text(encoding="utf-8")
    assert "SHARES_ENTITY" in source, (
        "stage6_store.py has no SHARES_ENTITY relationship. "
        "A connection between Documents that share an Entity must be added."
    )


@pytest.mark.asyncio
async def test_save_to_neo4j_creates_shares_entity_relationship():
    """_save_to_neo4j must create Document-SHARES_ENTITY-Document relationships from common Entities."""
    from app.pipeline.stage6_store import _save_to_neo4j

    run_calls: list[str] = []

    mock_session = AsyncMock()
    mock_session.run = AsyncMock(side_effect=lambda q, **kw: run_calls.append(q))
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=False)

    mock_driver = MagicMock()
    mock_driver.session = MagicMock(return_value=mock_session)

    state = {
        "doc_id": "doc-test-002",
        "metadata": {"title": "다른 문서", "category": "코딩컨벤션"},
        "chunks": [],
        "neo4j_entities": [{"name": "Python", "type": "Technology", "description": ""}],
        "neo4j_relations": [],
    }

    with patch("app.pipeline.stage6_store._get_neo4j_driver", return_value=mock_driver):
        await _save_to_neo4j(state)

    shares_queries = [q for q in run_calls if "SHARES_ENTITY" in q]
    assert len(shares_queries) >= 1, (
        f"The SHARES_ENTITY relationship MERGE query was not executed. Executed queries: {run_calls}"
    )


# ─── P4: Entity name normalization ───────────────────────────────────────

@pytest.mark.asyncio
async def test_save_to_neo4j_strips_entity_name_whitespace():
    """Leading/trailing whitespace must be removed from Entity names."""
    from app.pipeline.stage6_store import _save_to_neo4j

    saved_names: list[str] = []

    async def capture_run(query: str, **kwargs):
        if "MERGE (e:Entity" in query:
            saved_names.append(kwargs.get("name", ""))

    mock_session = AsyncMock()
    mock_session.run = AsyncMock(side_effect=capture_run)
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=False)

    mock_driver = MagicMock()
    mock_driver.session = MagicMock(return_value=mock_session)

    state = {
        "doc_id": "doc-test-003",
        "metadata": {"title": "테스트", "category": "코딩컨벤션"},
        "chunks": [],
        "neo4j_entities": [
            {"name": "  Python  ", "type": "Technology", "description": ""},
            {"name": "FastAPI ", "type": "Technology", "description": ""},
        ],
        "neo4j_relations": [],
    }

    with patch("app.pipeline.stage6_store._get_neo4j_driver", return_value=mock_driver):
        await _save_to_neo4j(state)

    assert "  Python  " not in saved_names, "whitespace around the Entity name was not removed"
    assert "FastAPI " not in saved_names, "whitespace after the Entity name was not removed"
    assert "Python" in saved_names, f"normalized name not found. Saved names: {saved_names}"
    assert "FastAPI" in saved_names, f"normalized name not found. Saved names: {saved_names}"
