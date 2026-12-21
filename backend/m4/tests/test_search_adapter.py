"""RAG search adapter unit tests — PgvectorAdapter handling of empty embeddings (mock-based, no real DB)."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.kms.search_adapter import PgvectorAdapter


@pytest.mark.asyncio
async def test_pgvector_adapter_search_with_empty_embedding_returns_empty_list():
    """If curator_agent returns an empty string for one category of query_fields, embed_query("") returns
    embedding=[] (Ollama behavior). If PgvectorAdapter.search() then sends
    'CAST([] AS vector)' to Postgres, asyncpg.exceptions.DataError
    ("vector must have at least 1 dimension") is raised — an empty embedding must be treated as an
    empty result without going to the DB (a bug that actually happened during regeneration)."""
    session = AsyncMock()
    session.execute.side_effect = AssertionError("empty embedding should not reach the DB")
    adapter = PgvectorAdapter(session)

    results = await adapter.search(embedding=[], category="코드성능검증")

    assert results == []


@pytest.mark.asyncio
async def test_pgvector_adapter_search_joins_parent_chunk_content():
    """Search results also return the parent chunk's content as parent_content (RAG search gap backlog —
    precise search with the Child + extra context from the Parent). Every row in chunk_embeddings has chunk_type='child'
    and points to its parent row through chunks.parent_chunk_id. PgvectorAdapter.search() must LEFT JOIN chunks and
    also SELECT parent.content as parent_content, so that build_card/ragas_eval can use the
    broader context."""
    mock_row = {
        "content": "child text",
        "metadata": {"category": "보안"},
        "parent_content": "parent text",
        "similarity": 0.9,
    }
    mock_result = MagicMock()
    mock_result.mappings.return_value.all.return_value = [mock_row]

    session = AsyncMock()
    session.execute = AsyncMock(return_value=mock_result)
    adapter = PgvectorAdapter(session)

    results = await adapter.search(embedding=[0.1, 0.2], category="보안")

    assert results == [mock_row]
    sql_text = str(session.execute.call_args.args[0])
    assert "parent_chunk_id" in sql_text
    assert "parent_content" in sql_text
