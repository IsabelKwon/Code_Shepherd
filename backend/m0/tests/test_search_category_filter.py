"""TDD (RED): search_kms category filter — reproduce asyncpg AmbiguousParameterError and verify the fix.

Bug: with category=None, asyncpg sends an untyped NULL → PostgreSQL fails at the parsing stage
    asyncpg.exceptions.AmbiguousParameterError: could not determine data type of parameter $2

Fix:
    1. Normalize the category input: None / "" / whitespace → None
    2. Make the type explicit with sqlalchemy bindparam(type_=String)

Under test:
    app.routes.kms_routes._normalize_category   (pure function, no DB needed)
    app.routes.kms_routes.build_search_params    (creates the SQL parameter dictionary)
"""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from sqlalchemy import String
from sqlalchemy import bindparam as sa_bindparam


# ---------------------------------------------------------------------------
# User Journey 1: category normalization
# ---------------------------------------------------------------------------

class TestNormalizeCategory:

    def test_none_returns_none(self):
        """category=None must return None."""
        from app.routes.kms_routes import _normalize_category

        assert _normalize_category(None) is None

    def test_empty_string_returns_none(self):
        """category='' must be normalized to None."""
        from app.routes.kms_routes import _normalize_category

        assert _normalize_category("") is None

    def test_whitespace_only_returns_none(self):
        """category='   ' must be normalized to None."""
        from app.routes.kms_routes import _normalize_category

        assert _normalize_category("   ") is None

    def test_valid_category_returned_as_is(self):
        """A valid category string must be returned as-is."""
        from app.routes.kms_routes import _normalize_category

        assert _normalize_category("보안") == "보안"

    def test_category_with_whitespace_preserved(self):
        """A valid category with leading/trailing whitespace must be returned stripped."""
        from app.routes.kms_routes import _normalize_category

        assert _normalize_category("  보안  ") == "보안"


# ---------------------------------------------------------------------------
# User Journey 2: the category bindparam type must be explicit in the SQL parameters
# ---------------------------------------------------------------------------

class TestSearchQueryBindparam:

    def test_search_sql_text_has_category_bindparam_with_type(self):
        """The search SQL TextClause must register the category bindparam as a String type."""
        from app.routes.kms_routes import _build_search_sql

        sql_clause = _build_search_sql()
        # bindparams must have 'category' set as a String type
        bound = {p.key: p for p in sql_clause._bindparams.values()}
        assert "category" in bound, (
            "the TextClause returned by _build_search_sql() has no 'category' bindparam."
        )
        assert isinstance(bound["category"].type, String), (
            "the type of the category bindparam is not String. "
            "if asyncpg sends an untyped NULL, PostgreSQL fails to infer the type."
        )

    def test_search_sql_text_contains_category_is_null_pattern(self):
        """The SQL must contain the category IS NULL OR = :category pattern."""
        from app.routes.kms_routes import _build_search_sql

        sql_str = _build_search_sql().text
        assert "category" in sql_str.lower()
        assert "IS NULL" in sql_str or "is null" in sql_str.lower()


# ---------------------------------------------------------------------------
# User Journey 3: works without a 500 error when category=None
# ---------------------------------------------------------------------------

class TestSearchKmsCategoryNone:

    @pytest.mark.asyncio
    async def test_search_without_category_does_not_raise(self):
        """Searching with category=None must not raise AmbiguousParameterError."""
        # Without a real DB, only check that session.execute is called
        mock_rows = MagicMock()
        mock_rows.mappings.return_value.fetchall.return_value = []

        mock_session = AsyncMock()
        mock_session.execute.return_value = mock_rows
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)

        mock_factory = MagicMock(return_value=mock_session)

        fake_embedding = [0.1] * 1024

        with (
            patch("app.routes.kms_routes._embed_query", return_value=fake_embedding),
            patch("app.routes.kms_routes._get_session_factory", return_value=mock_factory),
        ):
            from app.routes.kms_routes import search_kms

            current_user = {"team": "engineering", "user_id": "user-123"}
            result = await search_kms(
                q="보안 정책",
                limit=5,
                category=None,
                current_user=current_user,
            )

        # session.execute must have been called (no error at the parsing stage)
        mock_session.execute.assert_called_once()
        assert result is not None

    @pytest.mark.asyncio
    async def test_search_with_empty_string_category_treated_as_none(self):
        """category='' must be normalized to None and work."""
        mock_rows = MagicMock()
        mock_rows.mappings.return_value.fetchall.return_value = []

        mock_session = AsyncMock()
        mock_session.execute.return_value = mock_rows
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)

        mock_factory = MagicMock(return_value=mock_session)

        fake_embedding = [0.1] * 1024

        with (
            patch("app.routes.kms_routes._embed_query", return_value=fake_embedding),
            patch("app.routes.kms_routes._get_session_factory", return_value=mock_factory),
        ):
            from app.routes.kms_routes import search_kms

            current_user = {"team": "engineering", "user_id": "user-123"}
            result = await search_kms(
                q="보안 정책",
                limit=5,
                category="",
                current_user=current_user,
            )

        mock_session.execute.assert_called_once()
        # Check category in the parameters passed to the call
        call_args = mock_session.execute.call_args
        params = call_args[0][1] if call_args[0] else call_args[1].get("parameters", {})
        assert params.get("category") is None, (
            f"category='' was not normalized to None. Actual value: {params.get('category')}"
        )

    @pytest.mark.asyncio
    async def test_search_with_valid_category_passes_through(self):
        """category='보안' must be passed to the SQL as-is."""
        mock_rows = MagicMock()
        mock_rows.mappings.return_value.fetchall.return_value = []

        mock_session = AsyncMock()
        mock_session.execute.return_value = mock_rows
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)

        mock_factory = MagicMock(return_value=mock_session)

        fake_embedding = [0.1] * 1024

        with (
            patch("app.routes.kms_routes._embed_query", return_value=fake_embedding),
            patch("app.routes.kms_routes._get_session_factory", return_value=mock_factory),
        ):
            from app.routes.kms_routes import search_kms

            current_user = {"team": "engineering", "user_id": "user-123"}
            result = await search_kms(
                q="보안 정책",
                limit=5,
                category="보안",
                current_user=current_user,
            )

        mock_session.execute.assert_called_once()
        call_args = mock_session.execute.call_args
        params = call_args[0][1] if call_args[0] else call_args[1].get("parameters", {})
        assert params.get("category") == "보안"
