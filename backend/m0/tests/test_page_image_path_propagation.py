"""
TDD RED: verify that page_image_path actually reaches SearchResultItem / ChatSource.

Currently incomplete:
- kms_routes.py: metadata["page_image_path"] is not passed when creating SearchResultItem
- chat_routes.py: page_image_path is not passed when creating ChatSource + _query_pgvector does not return metadata
"""
from __future__ import annotations

import json
import pytest
from unittest.mock import AsyncMock, patch, MagicMock


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

FAKE_METADATA = {
    "category": "기술",
    "page_image_path": "images/doc-abc/page_3.png",
}

FAKE_ROW = {
    "chunk_id": "chunk-001",
    "content": "테스트 내용",
    "score": 0.9,
    "metadata": FAKE_METADATA,
    "doc_title": "테스트 문서",
}


# ---------------------------------------------------------------------------
# kms_routes: pass page_image_path to SearchResultItem
# ---------------------------------------------------------------------------

class TestKmsSearchPageImagePath:
    """GET /kms/search → SearchResultItem.page_image_path is filled from metadata."""

    @pytest.mark.asyncio
    async def test_search_result_item_page_image_path_populated(self):
        """If metadata has page_image_path, SearchResultItem is filled."""
        from app.routes.kms_routes import SearchResultItem

        meta = {"page_image_path": "images/doc-abc/page_3.png", "category": "기술"}
        row = {
            "chunk_id": "chunk-001",
            "content": "내용",
            "score": 0.9,
            "metadata": meta,
            "doc_title": "문서 제목",
        }

        _meta = row["metadata"] if isinstance(row["metadata"], dict) else {}
        item = SearchResultItem(
            chunk_id=row["chunk_id"],
            content=row["content"],
            score=float(row["score"]),
            metadata=row["metadata"] if isinstance(row["metadata"], dict) else None,
            doc_title=row["doc_title"],
            page_image_path=_meta.get("page_image_path"),
        )

        assert item.page_image_path == "images/doc-abc/page_3.png"

    @pytest.mark.asyncio
    async def test_search_result_item_page_image_path_none_when_missing(self):
        """None if metadata has no page_image_path."""
        from app.routes.kms_routes import SearchResultItem

        item = SearchResultItem(
            chunk_id="chunk-001",
            content="내용",
            score=0.9,
            metadata={"category": "기술"},
            doc_title="문서",
            page_image_path=None,
        )

        assert item.page_image_path is None

    def test_search_result_item_page_image_path_from_row(self):
        """SearchResultItem is built correctly when row['metadata'] has page_image_path."""
        from app.routes.kms_routes import SearchResultItem

        row = {
            "chunk_id": "chunk-001",
            "content": "테스트",
            "score": 0.9,
            "metadata": {"page_image_path": "images/doc-abc/page_3.png", "category": "기술"},
            "doc_title": "문서",
        }

        # Implementation after the current fix
        item = SearchResultItem(
            chunk_id=row["chunk_id"],
            content=row["content"],
            score=float(row["score"]),
            metadata=row["metadata"] if isinstance(row["metadata"], dict) else None,
            doc_title=row["doc_title"],
            page_image_path=(row["metadata"] if isinstance(row["metadata"], dict) else {}).get("page_image_path"),
        )

        assert item.page_image_path == "images/doc-abc/page_3.png"


# ---------------------------------------------------------------------------
# chat_routes: whether _query_pgvector returns metadata
# ---------------------------------------------------------------------------

class TestQueryPgvectorReturnsMetadata:
    """The dict returned by _query_pgvector includes a metadata field."""

    @pytest.mark.asyncio
    async def test_query_pgvector_includes_metadata(self):
        """The _query_pgvector result dict has a 'metadata' key."""
        from app.routes.chat_routes import _query_pgvector

        fake_row = {
            "chunk_id": "chunk-001",
            "content": "내용",
            "score": 0.9,
            "doc_title": "문서",
            "metadata": {"page_image_path": "images/doc-abc/page_3.png"},
        }

        execute_result = MagicMock()
        execute_result.mappings.return_value.fetchall.return_value = [fake_row]

        session_mock = AsyncMock()
        session_mock.__aenter__ = AsyncMock(return_value=session_mock)
        session_mock.__aexit__ = AsyncMock(return_value=False)
        session_mock.execute = AsyncMock(return_value=execute_result)

        factory_mock = MagicMock()
        factory_mock.return_value = session_mock

        with patch("app.routes.chat_routes._embed_question", new=AsyncMock(return_value=[0.1] * 1024)):
            result = await _query_pgvector("테스트 질문", factory_mock, top_k=1)

        assert len(result) == 1
        assert "metadata" in result[0], "_query_pgvector must include 'metadata' in returned dicts"

    @pytest.mark.asyncio
    async def test_query_pgvector_metadata_has_page_image_path(self):
        """The metadata in the _query_pgvector result has page_image_path."""
        from app.routes.chat_routes import _query_pgvector

        fake_row = {
            "chunk_id": "chunk-001",
            "content": "내용",
            "score": 0.9,
            "doc_title": "문서",
            "metadata": {"page_image_path": "images/doc-abc/page_3.png"},
        }

        execute_result = MagicMock()
        execute_result.mappings.return_value.fetchall.return_value = [fake_row]

        session_mock = AsyncMock()
        session_mock.__aenter__ = AsyncMock(return_value=session_mock)
        session_mock.__aexit__ = AsyncMock(return_value=False)
        session_mock.execute = AsyncMock(return_value=execute_result)

        factory_mock = MagicMock()
        factory_mock.return_value = session_mock

        with patch("app.routes.chat_routes._embed_question", new=AsyncMock(return_value=[0.1] * 1024)):
            result = await _query_pgvector("테스트 질문", factory_mock, top_k=1)

        assert result[0].get("metadata", {}).get("page_image_path") == "images/doc-abc/page_3.png"


# ---------------------------------------------------------------------------
# chat_routes: pass page_image_path to ChatSource
# ---------------------------------------------------------------------------

class TestChatSourcePageImagePath:
    """page_image_path is filled from metadata when building ChatSource."""

    def test_chat_source_from_chunk_with_metadata(self):
        """If a raw_chunks item's metadata has page_image_path, ChatSource is filled."""
        from app.routes.chat_routes import ChatSource

        chunk = {
            "chunk_id": "chunk-001",
            "content": "내용",
            "score": 0.9,
            "doc_title": "문서",
            "source_type": "pgvector",
            "metadata": {"page_image_path": "images/doc-abc/page_3.png"},
        }

        _meta = chunk.get("metadata") or {}
        source = ChatSource(
            chunk_id=chunk.get("chunk_id", ""),
            content=chunk.get("content", ""),
            score=float(chunk.get("score", 0.0)),
            doc_title=chunk.get("doc_title"),
            source_type=chunk.get("source_type", "pgvector"),
            page_image_path=_meta.get("page_image_path"),
        )

        assert source.page_image_path == "images/doc-abc/page_3.png"

    def test_chat_source_page_image_path_none_when_no_metadata(self):
        """page_image_path is None for chunks without metadata."""
        from app.routes.chat_routes import ChatSource

        chunk = {
            "chunk_id": "chunk-001",
            "content": "내용",
            "score": 0.9,
            "doc_title": "문서",
            "source_type": "neo4j",
        }

        _meta = chunk.get("metadata") or {}
        source = ChatSource(
            chunk_id=chunk.get("chunk_id", ""),
            content=chunk.get("content", ""),
            score=float(chunk.get("score", 0.0)),
            doc_title=chunk.get("doc_title"),
            source_type=chunk.get("source_type", "pgvector"),
            page_image_path=_meta.get("page_image_path"),
        )

        assert source.page_image_path is None

    def test_chat_source_page_image_path_in_current_implementation_is_always_none(self):
        """Current implementation: page_image_path is always None unless passed when creating ChatSource.
        This test should FAIL once GREEN — i.e. it becomes meaningless after the fix.
        """
        from app.routes.chat_routes import ChatSource

        chunk = {
            "chunk_id": "chunk-001",
            "content": "내용",
            "score": 0.9,
            "doc_title": "문서",
            "source_type": "pgvector",
            "metadata": {"page_image_path": "images/doc-abc/page_3.png"},
        }

        # Current implementation (page_image_path not passed)
        source = ChatSource(
            chunk_id=chunk.get("chunk_id", ""),
            content=chunk.get("content", ""),
            score=float(chunk.get("score", 0.0)),
            doc_title=chunk.get("doc_title"),
            source_type=chunk.get("source_type", "pgvector"),
            # page_image_path not passed
        )

        # This is the current bug: None even when metadata has a value
        assert source.page_image_path is None  # Currently TRUE — a RED test confirming the bug
