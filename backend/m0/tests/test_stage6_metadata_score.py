"""
TDD Cycle 6: stage6_store — save metadata_score to the DB

Problem:
  - DocPipelineState.metadata_score (Stage 5b output) is not saved to the documents table
  - the _save_document() INSERT has no metadata_score parameter
  - the Document ORM model has no metadata_score column

Goal:
  - include metadata_score in the _save_document() SQL
  - add metadata_score: Float, nullable=True to the Document ORM model
  - create Alembic migration 009
"""

from __future__ import annotations

import re
from unittest.mock import AsyncMock, MagicMock, call


DOC_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"


def _make_base_state(metadata_score: float | None = None) -> dict:
    return {
        "doc_id": DOC_ID,
        "source": "upload",
        "file_type": "md",
        "file_path": "",
        "original_filename": "test.md",
        "metadata": {"title": "테스트", "category": "AI_ML"},
        "quality_score": 0.9,
        "metadata_score": metadata_score,
        "parser_used": "direct_read",
        "doc_complexity": "LOW",
        "parsing_time_ms": 1000,
        "department_id": None,
        "user_id": None,
        "permission_level": "public",
        "visibility": "all",
        "file_hash": None,
    }


def _make_mock_session() -> tuple[AsyncMock, list[dict]]:
    """Returns an AsyncSession mock and a list that collects the executed parameters."""
    captured: list[dict] = []
    session = AsyncMock()

    async def mock_execute(query, params=None):
        if isinstance(params, dict):
            captured.append(dict(params))
        elif isinstance(params, list) and params:
            captured.extend(params)
        return MagicMock()

    session.execute = mock_execute
    return session, captured


class TestSaveDocumentMetadataScore:
    """Checks that `_save_document()` includes metadata_score in the SQL parameters."""

    async def test_metadata_score_in_sql_params(self):
        """state['metadata_score'] = 0.85 → SQL parameters include metadata_score = 0.85."""
        from app.pipeline.stage6_store import _save_document

        session, captured = _make_mock_session()
        state = _make_base_state(metadata_score=0.85)

        await _save_document(session, state, "markdown/path.md", "original/path.md")

        assert captured, "_save_document() does not call session.execute"
        params = captured[0]
        assert "metadata_score" in params, (
            f"no 'metadata_score' in the SQL parameters. Actual keys: {list(params.keys())}"
        )
        assert params["metadata_score"] == pytest.approx(0.85)

    async def test_none_metadata_score_passed_as_null(self):
        """Must be saved as NULL (None) when state has no metadata_score."""
        from app.pipeline.stage6_store import _save_document

        session, captured = _make_mock_session()
        state = _make_base_state(metadata_score=None)
        # Remove the metadata_score key from state entirely
        del state["metadata_score"]

        await _save_document(session, state, "markdown/path.md", "original/path.md")

        params = captured[0]
        assert "metadata_score" in params
        assert params["metadata_score"] is None

    async def test_zero_metadata_score_preserved(self):
        """metadata_score = 0.0 must also be saved as 0.0, not None."""
        from app.pipeline.stage6_store import _save_document

        session, captured = _make_mock_session()
        state = _make_base_state(metadata_score=0.0)

        await _save_document(session, state, "markdown/path.md", "original/path.md")

        params = captured[0]
        assert params["metadata_score"] == pytest.approx(0.0)


class TestDocumentOrmHasMetadataScore:
    """Checks that the Document ORM model has a metadata_score column."""

    def test_document_orm_has_metadata_score_attribute(self):
        """The Document class must have a metadata_score attribute."""
        from app.models import Document

        assert hasattr(Document, "metadata_score"), (
            "the Document ORM model has no 'metadata_score' column — app/models.py needs a fix"
        )

    def test_document_orm_metadata_score_is_nullable(self):
        """The metadata_score column must be nullable=True (compatibility with existing documents)."""
        from app.models import Document
        import sqlalchemy as sa

        col = Document.__table__.c.get("metadata_score")
        assert col is not None, "metadata_score column not found in the table"
        assert col.nullable is True, f"metadata_score.nullable = {col.nullable} (must be True)"


class TestAlembicMigration009:
    """Checks that Alembic migration 009 exists and adds metadata_score."""

    def test_migration_file_exists(self):
        """The file 009_add_metadata_score_to_documents.py must exist."""
        from pathlib import Path
        migration_path = Path(__file__).parent.parent / "alembic" / "versions" / "009_add_metadata_score_to_documents.py"
        assert migration_path.exists(), (
            f"migration file not found: {migration_path}\n"
            "Alembic migration 009 must be created"
        )

    def test_migration_adds_metadata_score_column(self):
        """The migration must contain the addition of the 'metadata_score' column."""
        from pathlib import Path
        migration_path = Path(__file__).parent.parent / "alembic" / "versions" / "009_add_metadata_score_to_documents.py"
        if not migration_path.exists():
            return  # Already failed in the test above
        content = migration_path.read_text(encoding="utf-8")
        assert "metadata_score" in content, "no 'metadata_score' in the migration file"


import pytest
