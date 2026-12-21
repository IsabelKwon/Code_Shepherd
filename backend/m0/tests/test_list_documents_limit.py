"""
test_list_documents_limit.py — limit boundary tests for the list_documents endpoint

Checks:
  - limit > 10000 → 422
  - limit <= 0    → 422
  - limit = 10000 → OK (not 422)
  - approved status filter → OK (included in ALLOWED_DOC_STATUSES)
"""

from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

import app.routes.kms_routes as kms_routes


# ---------------------------------------------------------------------------
# Fixtures — minimal app + DB mock
# ---------------------------------------------------------------------------

@pytest.fixture()
def client():
    """Test app with only the kms_routes router registered."""
    app = FastAPI()
    app.include_router(kms_routes.router)

    # DB session factory mock
    mock_session = AsyncMock(spec=AsyncSession)
    mock_result = MagicMock()
    mock_result.mappings.return_value.fetchone.return_value = {"count": 0}
    mock_result.mappings.return_value.fetchall.return_value = []
    mock_session.execute = AsyncMock(return_value=mock_result)
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=None)

    mock_factory = MagicMock(spec=async_sessionmaker)
    mock_factory.return_value = mock_session
    kms_routes._db_session_factory = mock_factory

    # Bypass the auth dependency
    from app.dependencies import get_current_kms_user
    app.dependency_overrides[get_current_kms_user] = lambda: {
        "user_id": "test-user", "role": "lead", "team": "dev"
    }

    with TestClient(app) as c:
        yield c

    kms_routes._db_session_factory = None
    app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# limit boundary tests
# ---------------------------------------------------------------------------

class TestListDocumentsLimit:
    def test_limit_10001_returns_422(self, client):
        resp = client.get("/kms/docs", params={"limit": 10001})
        assert resp.status_code == 422
        assert "10000" in resp.json()["detail"]

    def test_limit_0_returns_422(self, client):
        resp = client.get("/kms/docs", params={"limit": 0})
        assert resp.status_code == 422

    def test_limit_negative_returns_422(self, client):
        resp = client.get("/kms/docs", params={"limit": -1})
        assert resp.status_code == 422

    def test_limit_10000_returns_200(self, client):
        resp = client.get("/kms/docs", params={"limit": 10000})
        assert resp.status_code == 200

    def test_limit_100_returns_200(self, client):
        resp = client.get("/kms/docs", params={"limit": 100})
        assert resp.status_code == 200

    def test_approved_status_filter_returns_200(self, client):
        resp = client.get("/kms/docs", params={"status": "approved", "limit": 20})
        assert resp.status_code == 200

    def test_unknown_status_returns_422(self, client):
        resp = client.get("/kms/docs", params={"status": "unknown_xyz", "limit": 20})
        assert resp.status_code == 422
