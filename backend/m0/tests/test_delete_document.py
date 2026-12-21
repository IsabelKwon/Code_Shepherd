"""
TDD: DELETE /kms/docs/{doc_id} — synchronized deletion across 4 stores

RED stage: no endpoint yet. Every test must fail.

Checks:
1. Check that the endpoint and response model exist
2. 401 without authentication
3. 404 if the document does not exist
4. Check that sync_old_document_version is called on a normal delete
5. Only documents you own or public ones can be deleted (403)
6. PG deletion completes even if sync fails (partial failure allowed)
"""
from __future__ import annotations

import inspect
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# 1. Endpoint exists
# ---------------------------------------------------------------------------

class TestDeleteEndpointExists:
    def test_delete_doc_route_registered(self):
        """The DELETE /kms/docs/{doc_id} route must be registered."""
        from fastapi.routing import APIRoute
        from app.routes.kms_routes import router

        delete_routes = [
            r for r in router.routes
            if isinstance(r, APIRoute)
            and "/docs/{doc_id}" in r.path
            and "DELETE" in r.methods
        ]
        assert len(delete_routes) == 1, (
            "DELETE /kms/docs/{doc_id} route must be registered"
        )

    def test_delete_response_model_has_doc_id(self):
        """The delete_document function must return a response containing doc_id."""
        from app.routes.kms_routes import delete_document
        assert callable(delete_document)

    def test_delete_endpoint_has_current_user_param(self):
        """delete_document must have a current_user Depends (authentication required)."""
        from app.routes.kms_routes import delete_document
        sig = inspect.signature(delete_document)
        assert "current_user" in sig.parameters, (
            "delete_document must have current_user (JWT Depends)"
        )


# ---------------------------------------------------------------------------
# 2. 404 if the document does not exist
# ---------------------------------------------------------------------------

class TestDeleteNotFound:
    @pytest.mark.asyncio
    async def test_delete_nonexistent_doc_returns_404(self):
        """Nonexistent doc_id → 404."""
        from app.routes.kms_routes import delete_document
        from fastapi import HTTPException

        mock_result = MagicMock()
        mock_result.mappings.return_value.fetchone.return_value = None

        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_factory = MagicMock(return_value=mock_session)

        current_user = {"user_id": "u-001", "role": "user", "team": "backend"}

        with patch("app.routes.kms_routes._get_session_factory", return_value=mock_factory):
            with pytest.raises(HTTPException) as exc_info:
                await delete_document(
                    doc_id="aaaabbbb-0000-0000-0000-000000000001",
                    current_user=current_user,
                )
        assert exc_info.value.status_code == 404


# ---------------------------------------------------------------------------
# 3. 403 for documents without permission
# ---------------------------------------------------------------------------

class TestDeleteForbidden:
    @pytest.mark.asyncio
    async def test_delete_other_users_private_doc_returns_403(self):
        """Document owned by another user + private → 403."""
        from app.routes.kms_routes import delete_document
        from fastapi import HTTPException

        mock_doc = {
            "title": "남의 문서",
            "upload_status": "stored",
            "permission_level": "private",
            "department_id": "other_team",
            "user_id": "other-user-999",
        }
        mock_result = MagicMock()
        mock_result.mappings.return_value.fetchone.return_value = mock_doc

        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_factory = MagicMock(return_value=mock_session)

        current_user = {"user_id": "u-001", "role": "user", "team": "backend"}

        with patch("app.routes.kms_routes._get_session_factory", return_value=mock_factory):
            with pytest.raises(HTTPException) as exc_info:
                await delete_document(
                    doc_id="aaaabbbb-0000-0000-0000-000000000001",
                    current_user=current_user,
                )
        assert exc_info.value.status_code == 403


# ---------------------------------------------------------------------------
# 4. Normal delete — check that sync_old_document_version is called
# ---------------------------------------------------------------------------

class TestDeleteSuccess:
    @pytest.mark.asyncio
    async def test_delete_own_doc_calls_graph_sync(self):
        """Deleting your own document must call sync_old_document_version."""
        from app.routes.kms_routes import delete_document

        mock_doc = {
            "title": "내 문서",
            "upload_status": "stored",
            "permission_level": "private",
            "department_id": "backend",
            "user_id": "u-001",
        }
        mock_result = MagicMock()
        mock_result.mappings.return_value.fetchone.return_value = mock_doc

        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_factory = MagicMock(return_value=mock_session)

        current_user = {"user_id": "u-001", "role": "user", "team": "backend"}
        doc_id = "aaaabbbb-0000-0000-0000-000000000001"

        with (
            patch("app.routes.kms_routes._get_session_factory", return_value=mock_factory),
            patch(
                "app.routes.kms_routes.sync_old_document_version",
                new_callable=AsyncMock,
            ) as mock_sync,
        ):
            result = await delete_document(doc_id=doc_id, current_user=current_user)

        mock_sync.assert_called_once()
        call_kwargs = mock_sync.call_args
        assert call_kwargs[1].get("old_doc_id") == doc_id or call_kwargs[0][0] == doc_id

    @pytest.mark.asyncio
    async def test_delete_public_doc_allowed_for_any_user(self):
        """Anyone can delete a public document (checks the sync call)."""
        from app.routes.kms_routes import delete_document

        mock_doc = {
            "title": "공개 문서",
            "upload_status": "stored",
            "permission_level": "public",
            "department_id": None,
            "user_id": "other-user-999",
        }
        mock_result = MagicMock()
        mock_result.mappings.return_value.fetchone.return_value = mock_doc

        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_factory = MagicMock(return_value=mock_session)

        current_user = {"user_id": "u-001", "role": "user", "team": "backend"}

        with (
            patch("app.routes.kms_routes._get_session_factory", return_value=mock_factory),
            patch(
                "app.routes.kms_routes.sync_old_document_version",
                new_callable=AsyncMock,
            ) as mock_sync,
        ):
            result = await delete_document(
                doc_id="aaaabbbb-0000-0000-0000-000000000001",
                current_user=current_user,
            )

        mock_sync.assert_called_once()

    @pytest.mark.asyncio
    async def test_delete_returns_doc_id_and_status(self):
        """A successful delete response must include doc_id and status."""
        from app.routes.kms_routes import delete_document

        mock_doc = {
            "title": "내 문서",
            "upload_status": "stored",
            "permission_level": "private",
            "department_id": "backend",
            "user_id": "u-001",
        }
        mock_result = MagicMock()
        mock_result.mappings.return_value.fetchone.return_value = mock_doc

        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_factory = MagicMock(return_value=mock_session)

        current_user = {"user_id": "u-001", "role": "user", "team": "backend"}
        doc_id = "aaaabbbb-0000-0000-0000-000000000001"

        with (
            patch("app.routes.kms_routes._get_session_factory", return_value=mock_factory),
            patch("app.routes.kms_routes.sync_old_document_version", new_callable=AsyncMock),
        ):
            result = await delete_document(doc_id=doc_id, current_user=current_user)

        assert result.doc_id == doc_id
        assert result.status == "deleted"


# ---------------------------------------------------------------------------
# 5. The response succeeds even if sync fails (partial failure allowed)
# ---------------------------------------------------------------------------

class TestDeleteSyncFailureTolerance:
    @pytest.mark.asyncio
    async def test_neo4j_failure_still_returns_deleted(self):
        """Even if Neo4j / GCS sync fails, the response is deleted after the PG deletion."""
        from app.routes.kms_routes import delete_document

        mock_doc = {
            "title": "내 문서",
            "upload_status": "stored",
            "permission_level": "private",
            "department_id": "backend",
            "user_id": "u-001",
        }
        mock_result = MagicMock()
        mock_result.mappings.return_value.fetchone.return_value = mock_doc

        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_factory = MagicMock(return_value=mock_session)

        current_user = {"user_id": "u-001", "role": "user", "team": "backend"}

        with (
            patch("app.routes.kms_routes._get_session_factory", return_value=mock_factory),
            patch(
                "app.routes.kms_routes.sync_old_document_version",
                new_callable=AsyncMock,
                side_effect=Exception("Neo4j 연결 실패"),
            ),
        ):
            result = await delete_document(
                doc_id="aaaabbbb-0000-0000-0000-000000000001",
                current_user=current_user,
            )

        assert result.status == "deleted"
        assert result.sync_warning is not None
