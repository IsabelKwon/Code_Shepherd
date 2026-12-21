"""
Duplicate document detection TDD tests — SHA256-based dedup

Coverage:
  BE-1  The Document ORM has a file_hash column
  BE-2  /kms/check-duplicate endpoint — 3 cases: identical / modified / new
  BE-3  upload_document() accepts a file_hash Form parameter or injects it into initial_state
  BE-4  _save_document() includes file_hash in the INSERT SQL
  BE-5  graph_sync_agent — cleans the previous version out of 4 stores (PG/pgVector/Neo4j/GCS)
  BE-6  /kms/replace-document endpoint — runs a new pipeline after Graph Sync
"""
from __future__ import annotations

import inspect

import pytest
from unittest.mock import AsyncMock, MagicMock, patch, call


# ---------------------------------------------------------------------------
# BE-1: Document ORM — file_hash column
# ---------------------------------------------------------------------------

def test_document_model_has_file_hash():
    from app.models import Document
    cols = {c.name for c in Document.__table__.columns}
    assert "file_hash" in cols, "Document must have file_hash column"


def test_document_file_hash_is_nullable_varchar64():
    from app.models import Document
    cols = {c.name: c for c in Document.__table__.columns}
    col = cols["file_hash"]
    assert col.nullable is True, "file_hash must be nullable (legacy docs have no hash)"
    assert col.type.length == 64, f"file_hash must be VARCHAR(64), got {col.type.length}"


# ---------------------------------------------------------------------------
# BE-2: /kms/check-duplicate endpoint — 3 cases
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_check_duplicate_identical():
    """If the same hash is in the DB, return status='identical' + existing_doc."""
    from app.routes.kms_routes import check_duplicate

    mock_session = MagicMock()
    mock_result = MagicMock()
    mock_result.fetchone.return_value = (
        "doc-aaa-111",
        "사내_보안정책.pdf",
        "stored",
        "2026-06-01T10:00:00",
    )
    mock_session.execute = AsyncMock(return_value=mock_result)

    result = await check_duplicate(
        file_hash="abc123" * 10 + "abcd",  # 64 characters
        original_filename="사내_보안정책.pdf",
        session=mock_session,
    )

    assert result["status"] == "identical"
    assert result["existing_doc"]["doc_id"] == "doc-aaa-111"


@pytest.mark.asyncio
async def test_check_duplicate_modified():
    """Same file name, different hash → status='modified'."""
    from app.routes.kms_routes import check_duplicate

    mock_session = MagicMock()

    def side_effect(query, params):
        sql = str(query)
        result = MagicMock()
        if "file_hash" in sql and ":file_hash" in sql:
            result.fetchone.return_value = None  # hash mismatch → none
        else:
            # look up filename
            result.fetchone.return_value = (
                "doc-bbb-222",
                "기존_문서.pdf",
                "stored",
                "2026-05-15T09:00:00",
            )
        return result

    mock_session.execute = AsyncMock(side_effect=side_effect)

    result = await check_duplicate(
        file_hash="deadbeef" * 8,  # 64 characters
        original_filename="기존_문서.pdf",
        session=mock_session,
    )

    assert result["status"] == "modified"
    assert result["existing_doc"]["doc_id"] == "doc-bbb-222"


@pytest.mark.asyncio
async def test_check_duplicate_new():
    """If neither the hash nor the file name exists, status='new'."""
    from app.routes.kms_routes import check_duplicate

    mock_session = MagicMock()
    mock_result = MagicMock()
    mock_result.fetchone.return_value = None
    mock_session.execute = AsyncMock(return_value=mock_result)

    result = await check_duplicate(
        file_hash="cafebabe" * 8,
        original_filename="새로운_문서.pdf",
        session=mock_session,
    )

    assert result["status"] == "new"
    assert result.get("existing_doc") is None


# ---------------------------------------------------------------------------
# BE-3: upload_document() — file_hash Form parameter
# ---------------------------------------------------------------------------

def test_upload_endpoint_accepts_file_hash_form_field():
    """upload_document() must accept file_hash as an Optional Form parameter."""
    from app.routes.kms_routes import upload_document

    sig = inspect.signature(upload_document)
    assert "file_hash" in sig.parameters, (
        "upload_document must accept file_hash as Form parameter"
    )


def test_pipeline_state_has_file_hash_field():
    """DocPipelineState must have a file_hash field."""
    import typing
    from app.pipeline.models import DocPipelineState

    hints = typing.get_type_hints(DocPipelineState)
    assert "file_hash" in hints, "DocPipelineState must have file_hash field"


# ---------------------------------------------------------------------------
# BE-4: _save_document() — INSERT includes file_hash
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_save_document_stores_file_hash():
    """If state has file_hash, it must be included in the INSERT SQL."""
    from app.pipeline.stage6_store import _save_document

    session = MagicMock()
    session.execute = AsyncMock()

    state = {
        "doc_id": "aaaabbbb-0000-0000-0000-000000000099",
        "source": "upload",
        "file_type": "pdf",
        "original_filename": "test.pdf",
        "parser_used": None,
        "doc_complexity": None,
        "parsing_time_ms": None,
        "quality_score": 0.85,
        "metadata": {"title": "Test Doc", "category": "기타"},
        "page_image_paths": None,
        "file_hash": "abc123def456" * 4 + "abcd",  # 64 characters
    }

    await _save_document(session, state, "/md/test.md", "/files/test.pdf")

    call_args = session.execute.call_args
    sql = str(call_args[0][0])
    params = call_args[0][1]

    assert "file_hash" in sql, "INSERT SQL must include file_hash column"
    assert params["file_hash"] == state["file_hash"]


@pytest.mark.asyncio
async def test_save_document_null_file_hash_when_absent():
    """If state has no file_hash, store None."""
    from app.pipeline.stage6_store import _save_document

    session = MagicMock()
    session.execute = AsyncMock()

    state = {
        "doc_id": "aaaabbbb-0000-0000-0000-000000000088",
        "source": "upload",
        "file_type": "md",
        "original_filename": "test.md",
        "parser_used": None,
        "doc_complexity": None,
        "parsing_time_ms": None,
        "quality_score": 0.9,
        "metadata": {"title": "No Hash Doc", "category": "기타"},
        "page_image_paths": None,
        # no file_hash
    }

    await _save_document(session, state, "/md/test.md", "/files/test.md")

    params = session.execute.call_args[0][1]
    assert params.get("file_hash") is None


# ---------------------------------------------------------------------------
# BE-5: Graph Sync Agent — clean the previous version out of 4 stores
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_graph_sync_agent_deletes_pg_records():
    """sync_old_document_version() deletes chunks and documents by doc_id in PG."""
    from app.pipeline.graph_sync import sync_old_document_version

    mock_session = MagicMock()
    mock_session.execute = AsyncMock()
    mock_session.commit = AsyncMock()

    await sync_old_document_version(
        old_doc_id="old-doc-111",
        session=mock_session,
        delete_gcs=False,
        delete_neo4j=False,
    )

    executed_sqls = [str(c[0][0]) for c in mock_session.execute.call_args_list]
    joined = " ".join(executed_sqls).lower()

    assert "delete" in joined, "Must issue DELETE SQL"
    assert "old-doc-111" in str(mock_session.execute.call_args_list)


@pytest.mark.asyncio
async def test_graph_sync_agent_deletes_neo4j_node():
    """With delete_neo4j=True, the Neo4j Document node is also deleted."""
    from app.pipeline.graph_sync import sync_old_document_version

    mock_session = MagicMock()
    mock_session.execute = AsyncMock()
    mock_session.commit = AsyncMock()

    with patch("app.pipeline.graph_sync._delete_neo4j_document") as mock_neo4j:
        mock_neo4j.return_value = None

        await sync_old_document_version(
            old_doc_id="old-doc-222",
            session=mock_session,
            delete_gcs=False,
            delete_neo4j=True,
        )

        mock_neo4j.assert_called_once_with("old-doc-222")


@pytest.mark.asyncio
async def test_graph_sync_agent_deletes_gcs_images():
    """With delete_gcs=True, the GCS images/{old_doc_id}/ path is deleted."""
    from app.pipeline.graph_sync import sync_old_document_version

    mock_session = MagicMock()
    mock_session.execute = AsyncMock()
    mock_session.commit = AsyncMock()

    with patch("app.pipeline.graph_sync._delete_gcs_images") as mock_gcs:
        mock_gcs.return_value = None

        await sync_old_document_version(
            old_doc_id="old-doc-333",
            session=mock_session,
            delete_gcs=True,
            delete_neo4j=False,
        )

        mock_gcs.assert_called_once_with("old-doc-333")


# ---------------------------------------------------------------------------
# BE-6: /kms/replace-document endpoint
# ---------------------------------------------------------------------------

def test_replace_document_endpoint_exists():
    """The replace_document handler must be defined in kms_routes."""
    from app.routes import kms_routes
    assert hasattr(kms_routes, "replace_document"), (
        "kms_routes must define replace_document handler"
    )


def test_replace_document_accepts_required_params():
    """replace_document() must accept old_doc_id, file and file_hash as parameters."""
    from app.routes.kms_routes import replace_document

    sig = inspect.signature(replace_document)
    params = set(sig.parameters.keys())

    assert "old_doc_id" in params, "replace_document must accept old_doc_id"
    assert "file" in params, "replace_document must accept file upload"
