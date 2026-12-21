"""TDD (RED): Stage 5b — HITL branch when category_alternatives >= 2 (Phase 2).

Current problem:
    Documents from new domains that are not in the keyword list simply pass Stage 5b.
    Gemini already signals uncertainty through category_alternatives, but it is ignored.

Goal:
    len(category_alternatives) >= 2 → hitl_required=True
    len(category_alternatives) <= 1 → HITL is not triggered by this condition

Under test:
    app.pipeline.stage5b_metadata_validate_agent.stage5b_metadata_validate
"""

from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, patch


def _make_state(
    category_alternatives: list[str],
    category: str = "아키텍처",
    category_is_new: bool = False,
    title: str = "일반 기술 문서",
    markdown: str = "## 내용\n일반적인 기술 문서입니다.",
) -> dict:
    return {
        "doc_id": "test-doc-id",
        "metadata": {
            "title": title,
            "category": category,
            "tags": [],
        },
        "validated_markdown": markdown,
        "neo4j_entities": [],
        "category_is_new": category_is_new,
        "category_reasoning": "테스트 추론 근거",
        "category_alternatives": category_alternatives,
    }


# ---------------------------------------------------------------------------
# Journey 1: 2 or more Gemini alternatives → HITL branch
# ---------------------------------------------------------------------------

class TestCategoryAlternativesHitl:

    @pytest.mark.asyncio
    async def test_two_alternatives_triggers_hitl(self):
        """2 category_alternatives → hitl_required=True."""
        state = _make_state(category_alternatives=["보안", "아키텍처"])

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent._validate_with_llm",
            new_callable=AsyncMock,
            return_value=(0.9, []),
        ):
            from app.pipeline.stage5b_metadata_validate_agent import stage5b_metadata_validate
            result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is True, (
            "HITL was not triggered with 2 category_alternatives."
        )
        assert result["status"] == "hitl_pending"

    @pytest.mark.asyncio
    async def test_three_alternatives_triggers_hitl(self):
        """3 category_alternatives → hitl_required=True."""
        state = _make_state(category_alternatives=["보안", "아키텍처", "AI_ML"])

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent._validate_with_llm",
            new_callable=AsyncMock,
            return_value=(0.9, []),
        ):
            from app.pipeline.stage5b_metadata_validate_agent import stage5b_metadata_validate
            result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is True

    @pytest.mark.asyncio
    async def test_hitl_output_includes_alternatives(self):
        """On the HITL branch, category_alternatives must be included in the output."""
        alts = ["보안", "아키텍처"]
        state = _make_state(category_alternatives=alts)

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent._validate_with_llm",
            new_callable=AsyncMock,
            return_value=(0.9, []),
        ):
            from app.pipeline.stage5b_metadata_validate_agent import stage5b_metadata_validate
            result = await stage5b_metadata_validate(state)

        assert result.get("category_alternatives") == alts, (
            "without category_alternatives in the HITL output, the team lead cannot know which categories were candidates."
        )

    @pytest.mark.asyncio
    async def test_hitl_issues_mention_alternatives_count(self):
        """HITL metadata_issues must mention the number of alternatives."""
        state = _make_state(category_alternatives=["보안", "아키텍처"])

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent._validate_with_llm",
            new_callable=AsyncMock,
            return_value=(0.9, []),
        ):
            from app.pipeline.stage5b_metadata_validate_agent import stage5b_metadata_validate
            result = await stage5b_metadata_validate(state)

        issues_text = " ".join(result.get("metadata_issues", []))
        assert "2" in issues_text or "대안" in issues_text or "alternatives" in issues_text.lower(), (
            "the HITL issue message mentions neither the number of alternative categories nor '대안'."
        )


# ---------------------------------------------------------------------------
# Journey 2: 1 or fewer alternatives → HITL not triggered by the alternatives condition
# ---------------------------------------------------------------------------

class TestCategoryAlternativesNoHitl:

    @pytest.mark.asyncio
    async def test_one_alternative_does_not_trigger_alternatives_hitl(self):
        """1 category_alternatives → HITL not triggered by the alternatives condition."""
        state = _make_state(category_alternatives=["보안"])

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent._validate_with_llm",
            new_callable=AsyncMock,
            return_value=(0.9, []),  # Score is high enough
        ):
            from app.pipeline.stage5b_metadata_validate_agent import stage5b_metadata_validate
            result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is False, (
            "1 alternative is not an uncertainty signal. HITL was triggered by mistake."
        )

    @pytest.mark.asyncio
    async def test_zero_alternatives_does_not_trigger_alternatives_hitl(self):
        """0 category_alternatives → HITL not triggered by the alternatives condition."""
        state = _make_state(category_alternatives=[])

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent._validate_with_llm",
            new_callable=AsyncMock,
            return_value=(0.9, []),
        ):
            from app.pipeline.stage5b_metadata_validate_agent import stage5b_metadata_validate
            result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is False

    @pytest.mark.asyncio
    async def test_alternatives_check_is_independent_of_keyword_check(self):
        """Even a new domain missing from the keyword list goes to HITL when alternatives >= 2."""
        state = _make_state(
            category_alternatives=["보안", "아키텍처"],
            # A domain that is not in the keyword list
            markdown="## 뉴로모픽 컴퓨팅\n신경 회로 구조를 모방한 차세대 반도체 설계.",
            title="뉴로모픽 컴퓨팅 기술 개요",
        )

        with patch(
            "app.pipeline.stage5b_metadata_validate_agent._validate_with_llm",
            new_callable=AsyncMock,
            return_value=(0.85, []),
        ):
            from app.pipeline.stage5b_metadata_validate_agent import stage5b_metadata_validate
            result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is True, (
            "a new domain not in the keyword list passed HITL even though alternatives >= 2."
        )
