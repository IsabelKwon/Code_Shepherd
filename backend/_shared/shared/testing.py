"""Shared test fixtures — per-app AsyncClient, transaction-rollback DB session.

Usage example (each service's conftest.py):
    from shared.testing import rollback_session, make_test_client
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator
from typing import TYPE_CHECKING

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from .config import get_settings

if TYPE_CHECKING:
    from fastapi import FastAPI


@pytest.fixture(scope="session")
def event_loop_policy():
    """pytest-asyncio session-level event loop policy."""
    return asyncio.DefaultEventLoopPolicy()


def make_test_client(app: "FastAPI") -> AsyncClient:
    """Create an AsyncClient wrapping an ASGI app (no real network)."""
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest_asyncio.fixture
async def test_client(app: "FastAPI") -> AsyncGenerator[AsyncClient, None]:
    """AsyncClient fixture used when an app fixture is provided."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


# ---------------------------------------------------------------------------
# Transaction-rollback DB session fixture
# ---------------------------------------------------------------------------

@pytest_asyncio.fixture(scope="session")
async def test_engine():
    """Use a single engine for the whole test session."""
    settings = get_settings()
    engine = create_async_engine(settings.test_database_url, echo=False)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def rollback_session(test_engine) -> AsyncGenerator[AsyncSession, None]:
    """Open a transaction for each test and roll it back when the test ends.

    Uses a nested transaction (savepoint) for isolation so no changes remain in the real DB.
    """
    async with test_engine.connect() as conn:
        await conn.begin()
        # Nested transaction using SAVEPOINT
        async with conn.begin_nested() as nested:
            session_factory = sessionmaker(
                bind=conn,
                class_=AsyncSession,
                expire_on_commit=False,
            )
            async with session_factory() as session:
                yield session
            await nested.rollback()
        await conn.rollback()
