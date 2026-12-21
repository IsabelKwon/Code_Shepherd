"""
TDD: Stage 5 LLM latency measurement (T5)

Goal:
  stage5_metadata() must include stage5_latency_ms (int, in ms) in the returned dict.
  build_output_entry() must accept a stage5_latency_ms parameter and include it in the output.

Motivation:
  Current avg_processing_time_ms = 33,700ms — we do not know which stage is the bottleneck.
  Stage 5 (the Gemini LLM call) is the main suspect, so measure per-stage timing.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def _make_state(markdown: str = "# 테스트\n내용") -> dict:
    return {
        "doc_id": "test-doc-id",
        "validated_markdown": markdown,
        "chunks": [],
    }


_FAKE_GEMINI_RESPONSE = (
    '{"title":"테스트 문서","category":"AI_ML","category_reasoning":"테스트용",'
    '"category_alternatives":[],"team":null,"author":null,'
    '"tags":["테스트"],"entities":[]}'
)


class TestStage5LatencyInState:
    """Whether the dict returned by stage5_metadata() includes stage5_latency_ms."""

    @pytest.mark.asyncio
    async def test_returns_stage5_latency_ms_key(self):
        """A normal LLM response must return the stage5_latency_ms key."""
        from app.pipeline.stage5_metadata_agent import stage5_metadata

        with patch(
            "app.pipeline.stage5_metadata_agent.call_gemini_quality",
            new_callable=AsyncMock,
        ) as mock_gemini:
            mock_gemini.return_value = MagicMock(content=_FAKE_GEMINI_RESPONSE)
            result = await stage5_metadata(_make_state())

        assert "stage5_latency_ms" in result, (
            f"no stage5_latency_ms key. Actual returned keys: {sorted(result.keys())}"
        )

    @pytest.mark.asyncio
    async def test_stage5_latency_ms_is_non_negative_int(self):
        """stage5_latency_ms must be an integer of 0 or more."""
        from app.pipeline.stage5_metadata_agent import stage5_metadata

        with patch(
            "app.pipeline.stage5_metadata_agent.call_gemini_quality",
            new_callable=AsyncMock,
        ) as mock_gemini:
            mock_gemini.return_value = MagicMock(content=_FAKE_GEMINI_RESPONSE)
            result = await stage5_metadata(_make_state())

        latency = result.get("stage5_latency_ms")
        assert isinstance(latency, int), (
            f"stage5_latency_ms is not an int: {type(latency).__name__} = {latency}"
        )
        assert latency >= 0, f"stage5_latency_ms is negative: {latency}"

    @pytest.mark.asyncio
    async def test_stage5_latency_ms_recorded_on_llm_failure(self):
        """stage5_latency_ms must be recorded even when the LLM call fails (Exception)."""
        from app.pipeline.stage5_metadata_agent import stage5_metadata

        with patch(
            "app.pipeline.stage5_metadata_agent.call_gemini_quality",
            side_effect=Exception("Gemini API 오류"),
        ):
            result = await stage5_metadata(_make_state())

        assert "stage5_latency_ms" in result, (
            "stage5_latency_ms is missing in the LLM failure path (fallback) too"
        )
        assert isinstance(result["stage5_latency_ms"], int)
        assert result["stage5_latency_ms"] >= 0

    @pytest.mark.asyncio
    async def test_stage5_latency_ms_recorded_on_json_parse_failure(self):
        """stage5_latency_ms must be recorded even when JSON parsing fails."""
        from app.pipeline.stage5_metadata_agent import stage5_metadata

        with patch(
            "app.pipeline.stage5_metadata_agent.call_gemini_quality",
            new_callable=AsyncMock,
        ) as mock_gemini:
            mock_gemini.return_value = MagicMock(content="invalid json {{{{")
            result = await stage5_metadata(_make_state())

        assert "stage5_latency_ms" in result, (
            "stage5_latency_ms is missing in the JSON parsing failure path too"
        )


class TestBuildOutputEntryStage5Latency:
    """Whether build_output_entry() in run_pipeline.py includes stage5_latency_ms."""

    def test_build_output_entry_accepts_stage5_latency_ms(self):
        """build_output_entry() must accept the stage5_latency_ms parameter."""
        from tests.eval.run_pipeline import build_output_entry

        entry = build_output_entry(
            golden_id="md_01",
            doc_id="test-doc-id",
            file_type="md",
            title="테스트",
            category="AI_ML",
            tags=["테스트"],
            entities={},
            quality_score=0.9,
            status="stored",
            processing_time_ms=30000,
            child_chunk_count=10,
            stage5_latency_ms=8500,
        )

        assert "stage5_latency_ms" in entry, (
            f"no stage5_latency_ms in the build_output_entry return value. Keys: {sorted(entry.keys())}"
        )
        assert entry["stage5_latency_ms"] == 8500

    def test_build_output_entry_stage5_latency_ms_none_when_omitted(self):
        """Must default to None when stage5_latency_ms is not passed."""
        from tests.eval.run_pipeline import build_output_entry

        entry = build_output_entry(
            golden_id="md_01",
            doc_id="test-doc-id",
            file_type="md",
            title="테스트",
            category="AI_ML",
            tags=[],
            entities={},
            quality_score=0.9,
            status="stored",
        )

        assert entry.get("stage5_latency_ms") is None
