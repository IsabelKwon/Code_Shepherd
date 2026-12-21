"""Common fixtures for api-core tests — a separate in-memory DB for each test."""

from __future__ import annotations

import os

# Test-only tokens — set to fixed values before the real secrets in .env can override them
os.environ["INTERNAL_SERVICE_TOKEN"] = "dev-internal-token"

from shared.config import get_settings
get_settings.cache_clear()   # Clear lru_cache → pick up the env vars above

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.pool import StaticPool

from shared.db import Base, get_session
from app.main import app


@pytest_asyncio.fixture
async def db_session() -> AsyncSession:
    """Use a separate aiosqlite in-memory DB for each test."""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async_session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with async_session() as session:
        yield session

    await engine.dispose()


@pytest_asyncio.fixture
async def client(db_session) -> AsyncClient:
    """FastAPI test client — overrides the DB session with the in-memory one."""

    async def override_get_session():
        yield db_session

    app.dependency_overrides[get_session] = override_get_session

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac

    app.dependency_overrides.clear()
