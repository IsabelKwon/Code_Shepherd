"""TDD: build_pipeline — verify that kwargs reach stage6_store."""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch


def _make_mock_factory():
    """Minimal mock of SQLAlchemy async_sessionmaker."""
    factory = MagicMock()
    session = AsyncMock()
    session.__aenter__ = AsyncMock(return_value=session)
    session.__aexit__ = AsyncMock(return_value=False)
    factory.return_value = session
    return factory, session


def _make_mock_storage():
    storage = MagicMock()
    storage.upload_file = AsyncMock(return_value="gs://bucket/path")
    return storage


# ---------------------------------------------------------------------------
# Pipeline build — imports & compiles successfully
# ---------------------------------------------------------------------------

def test_build_pipeline_compiles_without_error():
    """build_pipeline() must return a graph without a TypeError.

    Bug fixed today: db_session_factory was missing when registering the stage6_store node,
    which raised a 'missing 1 required positional argument' TypeError.
    """
    from app.pipeline.graph import build_pipeline

    factory, _ = _make_mock_factory()
    storage = _make_mock_storage()

    # Passes if compilation itself succeeds without a TypeError
    pipeline = build_pipeline(db_session_factory=factory, storage=storage)
    assert pipeline is not None


# ---------------------------------------------------------------------------
# stage6_store — verify that db_session_factory is passed through fn_kwargs
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_stage6_store_receives_db_session_factory():
    """_wrap_with_harness must pass db_session_factory to stage6_store."""
    from app.pipeline.graph import _wrap_with_harness
    from shared.trace import DocPipelineStage

    factory, _ = _make_mock_factory()
    storage = _make_mock_storage()

    received: dict = {}

    async def fake_stage6(state, db_session_factory=None, storage=None):
        received["db_session_factory"] = db_session_factory
        received["storage"] = storage
        return {"status": "stored"}

    node_fn = _wrap_with_harness(
        DocPipelineStage.STORE_ROUTE,
        "StoreRouteAgent",
        fake_stage6,
        factory,
        db_session_factory=factory,
        storage=storage,
    )

    state = {
        "doc_id": "00000000-0000-0000-0000-000000000001",
        "status": "processing",
    }

    async def _run(fn, st, **kw):
        return await fn(st, **kw)

    with patch("app.pipeline.graph.AgentHarness") as MockHarness:
        instance = AsyncMock()
        instance.__aenter__ = AsyncMock(return_value=instance)
        instance.__aexit__ = AsyncMock(return_value=False)
        instance.run = AsyncMock(side_effect=_run)
        MockHarness.return_value = instance

        await node_fn(state)

    assert received["db_session_factory"] is factory, (
        "db_session_factory was not passed to stage6_store — "
        "the _wrap_with_harness kwargs bug fixed today may have come back."
    )
    assert received["storage"] is storage
