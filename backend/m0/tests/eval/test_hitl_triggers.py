"""
Unit tests for the Stage 5b MetadataValidateAgent HITL trigger conditions.

In the KMS, HITL is "a safety net that keeps wrong knowledge from being stored".
The cases below must branch to HITL:
  - title = "제목 없음" (Stage 5 fallback detected)
  - category not in VALID_CATEGORIES
  - new category suggested (category_is_new=True)
  - metadata_score < METADATA_QUALITY_THRESHOLD (0.7)

Conversely, normal documents must not go to HITL (prevents False HITL).
"""

from __future__ import annotations

import json
import pytest
from unittest.mock import AsyncMock, patch, MagicMock


# ---------------------------------------------------------------------------
# import the stage5b module
# ---------------------------------------------------------------------------

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "app"))

from app.pipeline.stage5b_metadata_validate_agent import (
    stage5b_metadata_validate,
    METADATA_QUALITY_THRESHOLD,
    FALLBACK_TITLE,
)


# ---------------------------------------------------------------------------
# Factory for a normal default state
# ---------------------------------------------------------------------------

def _make_state(
    title: str = "정상 문서 제목",
    category: str = "AI_ML",
    tags: list | None = None,
    category_is_new: bool = False,
    markdown: str = "# 정상 문서\n\n본문 내용입니다.",
    metadata_score_mock: float = 0.9,
) -> dict:
    return {
        "doc_id": "test-doc-001",
        "metadata": {
            "title": title,
            "category": category,
            "tags": tags or ["AI", "ML"],
        },
        "validated_markdown": markdown,
        "neo4j_entities": [{"name": "테스트", "type": "Concept"}],
        "category_is_new": category_is_new,
        "category_reasoning": "",
        "category_alternatives": [],
        "_mock_score": metadata_score_mock,
    }


def _llm_response(score: float, issues: list | None = None) -> str:
    return json.dumps({
        "score": score,
        "category_correct": score >= METADATA_QUALITY_THRESHOLD,
        "title_representative": score >= METADATA_QUALITY_THRESHOLD,
        "issues": issues or [],
    })


# ---------------------------------------------------------------------------
# Cases where HITL must be triggered
# ---------------------------------------------------------------------------

class TestHitlMustTrigger:

    @pytest.mark.asyncio
    async def test_fallback_title_triggers_hitl(self):
        """title = '제목 없음' triggers immediate rule-based HITL."""
        state = _make_state(title=FALLBACK_TITLE)

        result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is True
        assert result["status"] == "hitl_pending"
        assert any("제목" in issue for issue in result["metadata_issues"])

    @pytest.mark.asyncio
    async def test_empty_title_triggers_hitl(self):
        """title = '' triggers immediate rule-based HITL."""
        state = _make_state(title="")

        result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is True
        assert result["status"] == "hitl_pending"

    @pytest.mark.asyncio
    async def test_invalid_category_triggers_hitl(self):
        """An invalid category triggers immediate rule-based HITL."""
        state = _make_state(category="존재하지않는카테고리_XYZ")

        result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is True
        assert result["status"] == "hitl_pending"
        assert any("카테고리" in issue for issue in result["metadata_issues"])

    @pytest.mark.asyncio
    async def test_new_category_triggers_kb_evolution_hitl(self):
        """category_is_new=True triggers KB Evolution HITL (whether or not the category is valid)."""
        state = _make_state(
            category="신규카테고리_블록체인",
            category_is_new=True,
        )

        result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is True
        assert result["status"] == "hitl_pending"
        assert any("새 카테고리" in issue for issue in result["metadata_issues"])

    @pytest.mark.asyncio
    async def test_low_llm_score_triggers_hitl(self):
        """metadata_score < 0.7 triggers HITL after LLM validation."""
        state = _make_state(category="AI_ML")
        low_score_response = MagicMock()
        low_score_response.content = _llm_response(score=0.55)

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent.call_gemini_with_retry",
            new_callable=AsyncMock,
            return_value=low_score_response,
        ):
            result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is True
        assert result["status"] == "hitl_pending"
        assert result["metadata_score"] == pytest.approx(0.55)

    @pytest.mark.asyncio
    async def test_llm_api_failure_triggers_hitl(self):
        """HITL when the Gemini API call fails (conservative handling)."""
        state = _make_state(category="AI_ML")

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent.call_gemini_with_retry",
            new_callable=AsyncMock,
            side_effect=Exception("Gemini API 장애"),
        ):
            result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is True
        assert result["status"] == "hitl_pending"

    @pytest.mark.asyncio
    async def test_llm_json_parse_failure_triggers_hitl(self):
        """HITL when parsing the Gemini response JSON fails."""
        state = _make_state(category="AI_ML")
        bad_response = MagicMock()
        bad_response.content = "이것은 JSON이 아닙니다"

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent.call_gemini_with_retry",
            new_callable=AsyncMock,
            return_value=bad_response,
        ):
            result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is True
        assert result["status"] == "hitl_pending"


# ---------------------------------------------------------------------------
# Cases where HITL must not be triggered (prevents False HITL)
# ---------------------------------------------------------------------------

class TestHitlMustNotTrigger:

    @pytest.mark.asyncio
    async def test_valid_doc_passes_without_hitl(self):
        """A normal document (valid title and category, high score) passes without HITL."""
        state = _make_state(
            title="신입 개발자 온보딩 가이드",
            category="온보딩",
        )
        good_response = MagicMock()
        good_response.content = _llm_response(score=0.92)

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent.call_gemini_with_retry",
            new_callable=AsyncMock,
            return_value=good_response,
        ):
            result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is False
        assert result.get("status") != "hitl_pending"
        assert result["metadata_score"] == pytest.approx(0.92)

    @pytest.mark.asyncio
    async def test_borderline_score_above_threshold_passes(self):
        """A score just above the threshold (0.71) passes without HITL."""
        state = _make_state(category="AI_ML")
        border_response = MagicMock()
        border_response.content = _llm_response(score=0.71)

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent.call_gemini_with_retry",
            new_callable=AsyncMock,
            return_value=border_response,
        ):
            result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is False

    @pytest.mark.asyncio
    async def test_threshold_boundary_exactly_at_threshold_passes(self):
        """score == METADATA_QUALITY_THRESHOLD (0.7) does not trigger HITL."""
        state = _make_state(category="AI_ML")
        exact_response = MagicMock()
        exact_response.content = _llm_response(score=METADATA_QUALITY_THRESHOLD)

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent.call_gemini_with_retry",
            new_callable=AsyncMock,
            return_value=exact_response,
        ):
            result = await stage5b_metadata_validate(state)

        # score == threshold is not below it (hitl_required = score < threshold)
        assert result["hitl_required"] is False


# ---------------------------------------------------------------------------
# Verify the returned metadata_score
# ---------------------------------------------------------------------------

class TestMetadataScoreReturned:

    @pytest.mark.asyncio
    async def test_metadata_score_is_in_state_on_pass(self):
        """On pass, metadata_score must be included in state."""
        state = _make_state(category="AI_ML")
        resp = MagicMock()
        resp.content = _llm_response(score=0.85)

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent.call_gemini_with_retry",
            new_callable=AsyncMock,
            return_value=resp,
        ):
            result = await stage5b_metadata_validate(state)

        assert "metadata_score" in result
        assert result["metadata_score"] == pytest.approx(0.85)

    @pytest.mark.asyncio
    async def test_metadata_score_zero_on_rule_hitl(self):
        """On rule-based HITL, metadata_score = 0.0."""
        state = _make_state(title=FALLBACK_TITLE)
        result = await stage5b_metadata_validate(state)

        assert result["metadata_score"] == 0.0

    @pytest.mark.asyncio
    async def test_metadata_score_from_llm_on_llm_hitl(self):
        """On HITL from a low LLM score, metadata_score reflects the actual LLM score."""
        state = _make_state(category="AI_ML")
        resp = MagicMock()
        resp.content = _llm_response(score=0.45)

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent.call_gemini_with_retry",
            new_callable=AsyncMock,
            return_value=resp,
        ):
            result = await stage5b_metadata_validate(state)

        assert result["metadata_score"] == pytest.approx(0.45)
