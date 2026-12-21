"""
TDD: Security Guardrail — KMS endpoint authentication + permission filtering

RED stage: not implemented yet. Every test must fail.

Checks:
1. get_current_kms_user() — parses valid tokens, handles 401
2. /kms/upload — 401 without authentication; injects owner from current_user when authenticated
3. /kms/docs — 401 without authentication; applies the permission WHERE
4. /kms/docs/{id}/details — 401 without authentication; 403 for inaccessible documents
5. /kms/search — 401 without authentication; applies the permission WHERE
6. /ingest — works without authentication (keeps internal M1 calls)
"""
from __future__ import annotations

import inspect
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# 1. dependencies.py — get_current_kms_user
# ---------------------------------------------------------------------------

class TestGetCurrentKmsUser:
    def test_module_exists(self):
        """The dependencies.py file must exist."""
        from app import dependencies  # noqa: F401

    def test_function_exists(self):
        """The get_current_kms_user function must exist."""
        from app.dependencies import get_current_kms_user  # noqa: F401

    def test_returns_user_id_role_team(self):
        """Valid token → returns a dict with user_id, role and team."""
        from app.dependencies import get_current_kms_user
        from fastapi.security import HTTPAuthorizationCredentials

        fake_payload = {
            "sub": "user-uuid-001",
            "role": "admin",
            "team": "backend",
            "type": "access",
        }
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="faketoken")

        with patch("app.dependencies.decode_token", return_value=fake_payload):
            import asyncio
            result = asyncio.get_event_loop().run_until_complete(
                get_current_kms_user(credentials=creds)
            )

        assert result["user_id"] == "user-uuid-001"
        assert result["role"] == "admin"
        assert result["team"] == "backend"

    def test_no_token_raises_401(self):
        """HTTP 401 without a token."""
        from app.dependencies import get_current_kms_user
        from fastapi import HTTPException
        import asyncio

        with pytest.raises(HTTPException) as exc_info:
            asyncio.get_event_loop().run_until_complete(
                get_current_kms_user(credentials=None)
            )
        assert exc_info.value.status_code == 401

    def test_invalid_token_raises_401(self):
        """Invalid token → HTTP 401."""
        from app.dependencies import get_current_kms_user
        from fastapi import HTTPException
        from fastapi.security import HTTPAuthorizationCredentials
        import asyncio

        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="bad-token")
        with patch("app.dependencies.decode_token", side_effect=ValueError("Invalid token")):
            with pytest.raises(HTTPException) as exc_info:
                asyncio.get_event_loop().run_until_complete(
                    get_current_kms_user(credentials=creds)
                )
        assert exc_info.value.status_code == 401

    def test_missing_role_team_returns_none(self):
        """Token without role/team → returned filled with None (backward compatible)."""
        from app.dependencies import get_current_kms_user
        from fastapi.security import HTTPAuthorizationCredentials
        import asyncio

        fake_payload = {"sub": "user-uuid-002", "type": "access"}
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="faketoken")

        with patch("app.dependencies.decode_token", return_value=fake_payload):
            result = asyncio.get_event_loop().run_until_complete(
                get_current_kms_user(credentials=creds)
            )

        assert result["user_id"] == "user-uuid-002"
        assert result["role"] is None
        assert result["team"] is None


# ---------------------------------------------------------------------------
# 2. /kms/upload — current_user Depends + automatic owner injection
# ---------------------------------------------------------------------------

class TestUploadEndpointAuth:
    def test_upload_has_current_user_param(self):
        """The upload_document signature must have a current_user parameter."""
        from app.routes.kms_routes import upload_document
        sig = inspect.signature(upload_document)
        assert "current_user" in sig.parameters, (
            "upload_document must have current_user parameter (Depends)"
        )

    def test_upload_no_longer_accepts_user_id_from_form(self):
        """Clients cannot set user_id through the Form — removed from the parameters."""
        from app.routes.kms_routes import upload_document
        sig = inspect.signature(upload_document)
        # user_id must not remain as a Form parameter
        assert "user_id" not in sig.parameters, (
            "upload_document must NOT accept user_id as Form param (server injects from token)"
        )

    def test_upload_no_longer_accepts_department_id_from_form(self):
        """Clients cannot set department_id through the Form — removed from the parameters."""
        from app.routes.kms_routes import upload_document
        sig = inspect.signature(upload_document)
        assert "department_id" not in sig.parameters, (
            "upload_document must NOT accept department_id as Form param (server injects from token)"
        )


# ---------------------------------------------------------------------------
# 3. /kms/docs — permission WHERE filter
# ---------------------------------------------------------------------------

class TestListDocumentsPermission:
    def test_list_docs_has_current_user_param(self):
        """The list_documents signature must have a current_user parameter."""
        from app.routes.kms_routes import list_documents
        sig = inspect.signature(list_documents)
        assert "current_user" in sig.parameters

    @pytest.mark.asyncio
    async def test_list_docs_sql_includes_permission_filter(self):
        """The list_documents SQL must include the permission filter condition."""
        from app.routes.kms_routes import list_documents

        # Mock session_factory
        mock_count = MagicMock()
        mock_count.mappings.return_value.fetchone.return_value = {"count": 0}
        mock_list = MagicMock()
        mock_list.mappings.return_value.fetchall.return_value = []

        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(side_effect=[mock_count, mock_list])
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)

        mock_factory = MagicMock(return_value=mock_session)

        current_user = {"user_id": "u-001", "role": "user", "team": "backend"}

        with patch("app.routes.kms_routes._get_session_factory", return_value=mock_factory):
            await list_documents(current_user=current_user)

        # Check the permission filter in the SQL of the second execute call (LIST query)
        calls = mock_session.execute.call_args_list
        list_sql = str(calls[1][0][0]).lower()
        assert "permission_level" in list_sql or "department_id" in list_sql, (
            "list_documents SQL must include permission filter"
        )


# ---------------------------------------------------------------------------
# 4. /kms/docs/{doc_id}/details — 403 for inaccessible documents
# ---------------------------------------------------------------------------

class TestDocDetailsPermission:
    def test_details_has_current_user_param(self):
        """The get_doc_details signature must have a current_user parameter."""
        from app.routes.kms_routes import get_doc_details
        sig = inspect.signature(get_doc_details)
        assert "current_user" in sig.parameters

    @pytest.mark.asyncio
    async def test_details_returns_403_for_unauthorized_doc(self):
        """Document the current user cannot access (private, owned by another team) → 403."""
        from app.routes.kms_routes import get_doc_details
        from fastapi import HTTPException

        mock_doc_row = {
            "title": "비공개 문서",
            "file_type": "md",
            "upload_status": "stored",
            "created_at": None,
            "parser_used": None,
            "quality_score": None,
            "doc_complexity": None,
            "parsing_time_ms": None,
            # owned by another team, private
            "permission_level": "private",
            "department_id": "other_team",
            "user_id": "other-user-999",
        }

        mock_result = MagicMock()
        mock_result.mappings.return_value.fetchone.return_value = mock_doc_row

        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_factory = MagicMock(return_value=mock_session)

        current_user = {"user_id": "u-001", "role": "user", "team": "backend"}

        with patch("app.routes.kms_routes._get_session_factory", return_value=mock_factory):
            with pytest.raises(HTTPException) as exc_info:
                await get_doc_details(
                    doc_id="aaaabbbb-0000-0000-0000-000000000001",
                    current_user=current_user,
                )
        assert exc_info.value.status_code == 403


# ---------------------------------------------------------------------------
# 5. /kms/search — permission WHERE filter
# ---------------------------------------------------------------------------

class TestSearchPermission:
    def test_search_has_current_user_param(self):
        """The search_kms signature must have a current_user parameter."""
        from app.routes.kms_routes import search_kms
        sig = inspect.signature(search_kms)
        assert "current_user" in sig.parameters

    @pytest.mark.asyncio
    async def test_search_sql_includes_permission_filter(self):
        """The search SQL must include the permission filter."""
        from app.routes.kms_routes import search_kms

        mock_result = MagicMock()
        mock_result.mappings.return_value.fetchall.return_value = []
        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_factory = MagicMock(return_value=mock_session)

        current_user = {"user_id": "u-001", "role": "user", "team": "backend"}

        with (
            patch("app.routes.kms_routes._get_session_factory", return_value=mock_factory),
            patch("app.routes.kms_routes._embed_query", new_callable=AsyncMock, return_value=[0.1] * 5),
        ):
            await search_kms(q="test", current_user=current_user)

        call_sql = str(mock_session.execute.call_args[0][0]).lower()
        assert "permission_level" in call_sql or "department_id" in call_sql, (
            "search SQL must include permission filter"
        )


# ---------------------------------------------------------------------------
# 6. /ingest — keeps working without authentication (internal M1 calls)
# ---------------------------------------------------------------------------

class TestIngestNoAuth:
    def test_ingest_has_no_auth_dependency(self):
        """The /ingest endpoint must work without the get_current_kms_user Depends."""
        from app.main import app
        from fastapi.routing import APIRoute

        ingest_route = None
        for route in app.routes:
            if isinstance(route, APIRoute) and route.path == "/ingest":
                ingest_route = route
                break

        assert ingest_route is not None, "/ingest route must exist"

        # dependencies must not include get_current_kms_user
        dep_callables = [d.dependency for d in ingest_route.dependencies]
        try:
            from app.dependencies import get_current_kms_user
            assert get_current_kms_user not in dep_callables, (
                "/ingest must NOT require get_current_kms_user (M1 internal call)"
            )
        except ImportError:
            pass  # If dependencies.py has not been created — /ingest is safe


# ---------------------------------------------------------------------------
# 7. JWT Claim — issue_tokens includes role/team
# ---------------------------------------------------------------------------

class TestJwtClaimExtension:
    def test_issue_tokens_source_includes_role_and_team(self):
        """issue_tokens() in api-core/auth_service.py must include role and team in extra_claims.

        api-core uses package-relative imports internally, so this is verified by inspecting the source code.
        """
        import pathlib

        service_path = (
            pathlib.Path(__file__).parent.parent.parent
            / "api-core" / "app" / "services" / "auth_service.py"
        )
        source = service_path.read_text(encoding="utf-8")

        assert '"role": user.role' in source or "'role': user.role" in source, (
            "issue_tokens() must include 'role': user.role in extra_claims"
        )
        assert '"team": user.team' in source or "'team': user.team" in source, (
            "issue_tokens() must include 'team': user.team in extra_claims"
        )

    def test_create_access_token_accepts_role_team_claims(self):
        """shared.auth.create_access_token includes the role/team claims in the token."""
        import jwt as pyjwt
        from shared.auth import create_access_token

        with patch("shared.auth.get_settings") as mock_settings:
            mock_settings.return_value.jwt_secret = "test-secret"
            mock_settings.return_value.jwt_algorithm = "HS256"
            mock_settings.return_value.jwt_access_token_expire_minutes = 30

            token = create_access_token(
                subject="user-001",
                extra_claims={"role": "admin", "team": "backend"},
            )

        payload = pyjwt.decode(token, "test-secret", algorithms=["HS256"])
        assert payload["role"] == "admin"
        assert payload["team"] == "backend"
