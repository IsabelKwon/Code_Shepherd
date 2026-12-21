"""
P0 — dynamic loading tests for VALID_CATEGORIES

Current bug:
    When stage5_metadata_agent.py and stage5b_metadata_validate_agent.py import with
    `from _category_definitions import VALID_CATEGORIES`,
    a local binding is created, so even if lifespan updates `_category_definitions.VALID_CATEGORIES`,
    stage5/5b still see the original frozenset.

    Result: even after "인사정책" is added through KB Evolution, the next document triggers HITL again.

Expected behavior:
    1. After `_category_definitions.VALID_CATEGORIES` is updated,
       the stage5_metadata function must return `is_new=False`.
    2. The stage5b rule check must behave the same way.
    3. The lifespan in main.py must call `get_valid_categories()` and
       update `_category_definitions.VALID_CATEGORIES`.
"""

from __future__ import annotations

import importlib
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import app.pipeline._category_definitions as _cat_defs


# ─── Shared fixtures ───────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def restore_valid_categories():
    """Restores the original VALID_CATEGORIES after each test."""
    original = _cat_defs.VALID_CATEGORIES
    yield
    _cat_defs.VALID_CATEGORIES = original


# ─── Test 1: stage5 — is_new changes when the module variable is updated ──────

@pytest.mark.asyncio
async def test_stage5_new_category_recognized_after_module_update():
    """
    After _cat_defs.VALID_CATEGORIES is updated, stage5 must return is_new=False.

    The current implementation uses a local binding, so this test is RED.
    """
    from app.pipeline.stage5_metadata_agent import stage5_metadata

    # Simulate the state where "인사정책" has been added to the DB
    _cat_defs.VALID_CATEGORIES = _cat_defs.VALID_CATEGORIES | {"인사정책"}

    mock_metadata = {
        "title": "인사 규정 문서",
        "category": "인사정책",
        "category_reasoning": "인사 규정에 관한 문서",
        "category_alternatives": ["기타"],
        "team": None,
        "author": None,
        "tags": [],
        "source": "upload",
    }

    with patch(
        "app.pipeline.stage5_metadata_agent._extract_metadata",
        new=AsyncMock(return_value=(mock_metadata, [])),
    ):
        state = {
            "doc_id": "test-doc-001",
            "validated_markdown": "# 인사 규정\n\n회사 인사 규정입니다.",
            "chunks": [],
        }
        result = await stage5_metadata(state)

    # Key assertion: a category added to the DB must have is_new=False
    assert result["category_is_new"] is False, (
        f"category_is_new={result['category_is_new']} — "
        "stage5 returns is_new=True even though _cat_defs.VALID_CATEGORIES was updated. "
        "stage5 is using a local binding instead of the module variable."
    )


# ─── Test 2: stage5b — rule check passes when the module variable is updated ──

@pytest.mark.asyncio
async def test_stage5b_new_category_passes_rule_check_after_module_update():
    """
    After _cat_defs.VALID_CATEGORIES is updated, the stage5b rule check must not trigger HITL.

    The current implementation uses a local binding, so this test is RED.
    """
    from app.pipeline.stage5b_metadata_validate_agent import stage5b_metadata_validate

    # Simulate the state where "인사정책" has been added to the DB
    _cat_defs.VALID_CATEGORIES = _cat_defs.VALID_CATEGORIES | {"인사정책"}

    state = {
        "doc_id": "test-doc-001",
        "validated_markdown": "# 인사 규정\n\n회사 인사 규정입니다.",
        "metadata": {
            "title": "인사 규정 문서",
            "category": "인사정책",
            "tags": [],
        },
        "neo4j_entities": [],
        "category_is_new": False,
        "category_reasoning": "",
        "category_alternatives": [],
    }

    with patch(
        "app.pipeline.stage5b_metadata_validate_agent._validate_with_llm",
        new=AsyncMock(return_value=(0.9, [])),
    ):
        result = await stage5b_metadata_validate(state)

    # Key assertion: a category added to the DB must not trigger HITL in the rule check
    assert result.get("hitl_required") is False, (
        f"hitl_required={result.get('hitl_required')} — "
        "stage5b judged '인사정책' to be an invalid category. "
        "VALID_CATEGORIES local binding problem."
    )


# ─── Test 3: lifespan — updates the module variable after get_valid_categories ─

@pytest.mark.asyncio
async def test_lifespan_updates_valid_categories_from_db():
    """
    The lifespan in main.py must read the categories from the DB and update
    _cat_defs.VALID_CATEGORIES.

    The current lifespan does not have this code, so this test is RED.
    """
    db_categories = frozenset({"코딩컨벤션", "아키텍처", "온보딩", "보안", "배포", "기타", "인사정책"})

    mock_session_factory = MagicMock()

    with patch(
        "app.categories_db.get_valid_categories",
        new=AsyncMock(return_value=db_categories),
    ) as mock_get, patch(
        "shared.db._AsyncSessionFactory",
        mock_session_factory,
    ), patch(
        "app.storage.get_storage",
        return_value=MagicMock(),
    ), patch(
        "app.pipeline.graph.build_pipeline",
        return_value=MagicMock(),
    ), patch(
        "shared.logging.configure_logging",
    ):
        # Run lifespan directly
        from app.main import lifespan
        mock_app = MagicMock()
        async with lifespan(mock_app):
            pass

    # Key assertion: VALID_CATEGORIES includes "인사정책" after lifespan ends
    assert "인사정책" in _cat_defs.VALID_CATEGORIES, (
        "the lifespan does not call get_valid_categories() "
        "to update _cat_defs.VALID_CATEGORIES."
    )


# ─── Test 4: the existing default categories are always valid ──────────────────

def test_default_categories_always_valid():
    """The 6 default Korean categories in the DB must always be in VALID_CATEGORIES."""
    defaults = {"코딩컨벤션", "아키텍처", "온보딩", "보안", "배포", "기타"}
    assert defaults.issubset(_cat_defs.VALID_CATEGORIES), (
        f"default category missing from VALID_CATEGORIES: "
        f"{defaults - _cat_defs.VALID_CATEGORIES}"
    )
