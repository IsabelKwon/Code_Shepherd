"""
TDD Cycle 5: add the chunk_embedding_rate KPI

Problem:
  - The evaluation report cannot show whether child chunks were actually embedded in pgVector
  - Ratio of child_chunk_count (extracted by the pipeline) vs embedded_chunk_count (stored in the DB)

Goal:
  - Add compute_chunk_embedding_kpis()
  - Add child_chunk_count / embedded_chunk_count fields to PipelineResult
  - file mode proxy: if stored + child_chunk_count is present, embedded = child_chunk_count
  - Target threshold: ≥ 0.90
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest
from run_eval import PipelineResult, compute_chunk_embedding_kpis


def _make_result(
    golden_id: str,
    status: str = "stored",
    child_chunk_count: int | None = None,
    embedded_chunk_count: int | None = None,
) -> PipelineResult:
    return PipelineResult(
        doc_id=golden_id,
        golden_id=golden_id,
        title="테스트",
        category="AI_ML",
        tags=[],
        entities={"Technology": ["GPT-4"]},
        quality_score=0.9,
        status=status,
        file_type="md",
        child_chunk_count=child_chunk_count,
        embedded_chunk_count=embedded_chunk_count,
    )


class TestChunkEmbeddingRate:
    """Unit tests for compute_chunk_embedding_kpis()."""

    def test_all_chunks_embedded_returns_1(self):
        """If every child chunk is embedded, rate = 1.0."""
        results = [
            _make_result("md_01", child_chunk_count=10, embedded_chunk_count=10),
            _make_result("md_02", child_chunk_count=5,  embedded_chunk_count=5),
        ]
        kpis = compute_chunk_embedding_kpis(results)
        assert kpis["chunk_embedding_rate"] == pytest.approx(1.0)

    def test_partial_embedding_returns_correct_ratio(self):
        """When only some are embedded, compute the overall ratio correctly."""
        results = [
            _make_result("md_01", child_chunk_count=10, embedded_chunk_count=9),
            _make_result("md_02", child_chunk_count=10, embedded_chunk_count=10),
        ]
        kpis = compute_chunk_embedding_kpis(results)
        # 19 / 20 = 0.95
        assert kpis["chunk_embedding_rate"] == pytest.approx(0.95)

    def test_stored_without_explicit_embedded_count_uses_child_as_proxy(self):
        """If a stored document has no embedded_chunk_count, use child_chunk_count as a proxy."""
        results = [_make_result("md_01", child_chunk_count=8, embedded_chunk_count=None)]
        kpis = compute_chunk_embedding_kpis(results)
        # proxy: stored → embedded = child_chunk_count
        assert kpis["chunk_embedding_rate"] == pytest.approx(1.0)
        assert kpis["total_child_chunks"] == 8
        assert kpis["total_embedded_chunks"] == 8

    def test_hitl_and_error_docs_excluded(self):
        """hitl_pending / error documents are excluded from the aggregate."""
        results = [
            _make_result("md_01", child_chunk_count=10, embedded_chunk_count=10),
            _make_result("md_02", status="hitl_pending", child_chunk_count=8, embedded_chunk_count=8),
            _make_result("md_03", status="error", child_chunk_count=5, embedded_chunk_count=5),
        ]
        kpis = compute_chunk_embedding_kpis(results)
        # stored = md_01 only → 10/10
        assert kpis["chunk_embedding_rate"] == pytest.approx(1.0)
        assert kpis["total_child_chunks"] == 10

    def test_no_chunk_count_info_returns_not_available(self):
        """Without chunk count information, return rate = None (N/A)."""
        results = [_make_result("md_01", child_chunk_count=None, embedded_chunk_count=None)]
        kpis = compute_chunk_embedding_kpis(results)
        assert kpis["chunk_embedding_rate"] is None

    def test_empty_input_returns_not_available(self):
        """If the input is empty, rate = None."""
        kpis = compute_chunk_embedding_kpis([])
        assert kpis["chunk_embedding_rate"] is None

    def test_returns_required_keys(self):
        """The returned dict must contain the required keys."""
        results = [_make_result("md_01", child_chunk_count=5, embedded_chunk_count=5)]
        kpis = compute_chunk_embedding_kpis(results)
        for key in ("chunk_embedding_rate", "total_child_chunks", "total_embedded_chunks"):
            assert key in kpis, f"missing key: {key}"

    def test_zero_child_chunks_not_included_in_denominator(self):
        """Documents with child_chunk_count = 0 do not affect the denominator."""
        results = [
            _make_result("md_01", child_chunk_count=10, embedded_chunk_count=10),
            _make_result("md_02", child_chunk_count=0,  embedded_chunk_count=0),
        ]
        kpis = compute_chunk_embedding_kpis(results)
        assert kpis["chunk_embedding_rate"] == pytest.approx(1.0)
        assert kpis["total_child_chunks"] == 10


class TestPipelineResultChunkFields:
    """Check that PipelineResult has the child_chunk_count / embedded_chunk_count fields."""

    def test_pipeline_result_has_child_chunk_count(self):
        """PipelineResult must accept the child_chunk_count field."""
        result = _make_result("md_01", child_chunk_count=10)
        assert result.child_chunk_count == 10

    def test_pipeline_result_has_embedded_chunk_count(self):
        """PipelineResult must accept the embedded_chunk_count field."""
        result = _make_result("md_01", embedded_chunk_count=8)
        assert result.embedded_chunk_count == 8

    def test_pipeline_result_chunk_fields_default_to_none(self):
        """The chunk count fields default to None."""
        result = PipelineResult(
            doc_id="test",
            golden_id="md_01",
            title=None,
            category=None,
            tags=[],
            entities={},
        )
        assert result.child_chunk_count is None
        assert result.embedded_chunk_count is None
