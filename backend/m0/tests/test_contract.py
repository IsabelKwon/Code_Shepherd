"""Contract tests — m0 endpoints return 200 with the contract DTOs."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.mark.asyncio
async def test_health(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_ingest_contract(client):
    """POST /ingest: receives the contract DTO → returns 200 in the contract shape."""
    payload = {
        "task_id": "task-001",
        "source": "upload",
        "doc_id": "doc-abc",
        "trace_id": "trace-xyz",
    }
    resp = await client.post("/ingest", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    # Check the contract fields
    assert data["task_id"] == "task-001"
    assert "status" in data
    assert "message" in data


@pytest.mark.asyncio
async def test_ingest_requires_task_id(client):
    """422 without task_id."""
    resp = await client.post("/ingest", json={"doc_id": "doc-abc", "source": "upload"})
    assert resp.status_code == 422
