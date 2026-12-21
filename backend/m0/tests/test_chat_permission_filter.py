"""
TDD Cycle: chat_routes — bug: missing permission filter in the else branch

Bug:
  When an unknown storage type reaches the storage branching in the chat() endpoint,
  the else branch runs and calls _query_pgvector() without user_team/user_id.
  → Chunks from the whole DB could enter the RAG context without a permission filter.

Goal:
  The else branch must also pass user_team and user_id to _query_pgvector.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest


FAKE_USER = {"user_id": "user-123", "team": "team-alpha", "role": "member"}
FAKE_QUESTION = "테스트 질문입니다"


def _make_intent_mock(storages: list[str]):
    """Mock _classify_intent to return the given storages."""
    result = MagicMock()
    result.storages = storages
    result.intent = "semantic"
    return AsyncMock(return_value=result)


class TestChatElseBranchPermissionFilter:
    """Verify that the else branch of the storage branching passes the permission parameters."""

    @pytest.mark.asyncio
    async def test_unknown_storage_passes_user_team_to_pgvector(self):
        """Unknown storage type → else branch → user_team is passed to _query_pgvector."""
        from app.routes.chat_routes import chat

        captured_kwargs: list[dict] = []

        async def mock_query_pgvector(*args, **kwargs):
            captured_kwargs.append(kwargs)
            return []

        mock_request = MagicMock()
        mock_request.question = FAKE_QUESTION
        mock_request.top_k = 5
        mock_request.storages = None

        with (
            patch("app.routes.chat_routes._classify_intent", _make_intent_mock(["unknown_storage"])),
            patch("app.routes.chat_routes._query_pgvector", side_effect=mock_query_pgvector),
            patch("app.routes.chat_routes._generate_answer", AsyncMock(return_value="답변")),
            patch("app.routes.chat_routes._collect_page_images", AsyncMock(return_value=[])),
            patch("app.routes.chat_routes._get_session_factory", return_value=MagicMock()),
        ):
            await chat(mock_request, MagicMock(), FAKE_USER)

        assert captured_kwargs, "_query_pgvector was not called"
        kwargs = captured_kwargs[0]
        assert "user_team" in kwargs, (
            f"user_team missing in the else branch. Actual kwargs: {list(kwargs.keys())}"
        )
        assert kwargs["user_team"] == "team-alpha", (
            f"user_team mismatch. Expected: 'team-alpha', actual: {kwargs.get('user_team')}"
        )

    @pytest.mark.asyncio
    async def test_unknown_storage_passes_user_id_to_pgvector(self):
        """Unknown storage type → else branch → user_id is passed to _query_pgvector."""
        from app.routes.chat_routes import chat

        captured_kwargs: list[dict] = []

        async def mock_query_pgvector(*args, **kwargs):
            captured_kwargs.append(kwargs)
            return []

        mock_request = MagicMock()
        mock_request.question = FAKE_QUESTION
        mock_request.top_k = 5
        mock_request.storages = None

        with (
            patch("app.routes.chat_routes._classify_intent", _make_intent_mock(["unknown_storage"])),
            patch("app.routes.chat_routes._query_pgvector", side_effect=mock_query_pgvector),
            patch("app.routes.chat_routes._generate_answer", AsyncMock(return_value="답변")),
            patch("app.routes.chat_routes._collect_page_images", AsyncMock(return_value=[])),
            patch("app.routes.chat_routes._get_session_factory", return_value=MagicMock()),
        ):
            await chat(mock_request, MagicMock(), FAKE_USER)

        kwargs = captured_kwargs[0]
        assert "user_id" in kwargs, (
            f"user_id missing in the else branch. Actual kwargs: {list(kwargs.keys())}"
        )
        assert kwargs["user_id"] == "user-123", (
            f"user_id mismatch. Expected: 'user-123', actual: {kwargs.get('user_id')}"
        )

    @pytest.mark.asyncio
    async def test_pgvector_storage_still_passes_user_context(self):
        """The normal pgvector branch also passes the permission parameters correctly (regression)."""
        from app.routes.chat_routes import chat

        captured_kwargs: list[dict] = []

        async def mock_query_pgvector(*args, **kwargs):
            captured_kwargs.append(kwargs)
            return []

        mock_request = MagicMock()
        mock_request.question = FAKE_QUESTION
        mock_request.top_k = 5
        mock_request.storages = None

        with (
            patch("app.routes.chat_routes._classify_intent", _make_intent_mock(["pgvector"])),
            patch("app.routes.chat_routes._query_pgvector", side_effect=mock_query_pgvector),
            patch("app.routes.chat_routes._generate_answer", AsyncMock(return_value="답변")),
            patch("app.routes.chat_routes._collect_page_images", AsyncMock(return_value=[])),
            patch("app.routes.chat_routes._get_session_factory", return_value=MagicMock()),
        ):
            await chat(mock_request, MagicMock(), FAKE_USER)

        assert captured_kwargs, "_query_pgvector was not called"
        kwargs = captured_kwargs[0]
        assert kwargs.get("user_team") == "team-alpha"
        assert kwargs.get("user_id") == "user-123"
