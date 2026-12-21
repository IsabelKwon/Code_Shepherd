"""
TDD Cycle 4: add the neo4j_synced_rate KPI

Problem:
  - The evaluation report cannot show whether documents were synced to Neo4j
  - Measure by proxy with the entities field of pipeline_output.json (file mode)

Goal:
  - Share of stored documents with a non-empty entities dict = neo4j_synced_rate
  - Add the compute_neo4j_kpis() function
  - Target threshold: ≥ 0.80
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest
from run_eval import PipelineResult, compute_neo4j_kpis


def _make_result(
    golden_id: str,
    status: str = "stored",
    entities: dict | None = None,
) -> PipelineResult:
    return PipelineResult(
        doc_id=golden_id,
        golden_id=golden_id,
        title="테스트",
        category="AI_ML",
        tags=[],
        entities=entities if entities is not None else {},
        quality_score=0.9,
        status=status,
        file_type="md",
    )


_SAMPLE_ENTITIES = {"Technology": ["GPT-4", "Claude"], "Concept": ["LLM"]}


class TestNeo4jSyncedRate:
    """Unit tests for compute_neo4j_kpis()."""

    def test_all_stored_with_entities_returns_1(self):
        """If every stored document has entities, rate = 1.0."""
        results = [
            _make_result("md_01", entities=_SAMPLE_ENTITIES),
            _make_result("md_02", entities={"Pattern": ["RAG"]}),
        ]
        kpis = compute_neo4j_kpis(results)
        assert kpis["neo4j_synced_rate"] == 1.0

    def test_half_stored_with_entities_returns_half(self):
        """If only 1 of 2 stored documents has entities, rate = 0.5."""
        results = [
            _make_result("md_01", entities=_SAMPLE_ENTITIES),
            _make_result("md_02", entities={}),
        ]
        kpis = compute_neo4j_kpis(results)
        assert kpis["neo4j_synced_rate"] == pytest.approx(0.5)

    def test_hitl_and_error_excluded_from_denominator(self):
        """hitl_pending / error documents are excluded from the denominator."""
        results = [
            _make_result("md_01", entities=_SAMPLE_ENTITIES),
            _make_result("md_02", status="hitl_pending", entities=_SAMPLE_ENTITIES),
            _make_result("md_03", status="error", entities=_SAMPLE_ENTITIES),
        ]
        kpis = compute_neo4j_kpis(results)
        # stored = md_01 only → 1/1 = 1.0
        assert kpis["neo4j_synced_rate"] == 1.0
        assert kpis["stored_count"] == 1

    def test_no_stored_docs_returns_zero(self):
        """With no stored documents, rate = 0.0."""
        results = [
            _make_result("md_01", status="error"),
            _make_result("md_02", status="hitl_pending"),
        ]
        kpis = compute_neo4j_kpis(results)
        assert kpis["neo4j_synced_rate"] == 0.0

    def test_empty_entities_dict_counts_as_not_synced(self):
        """An empty entities dict {} counts as not synced."""
        results = [_make_result("md_01", entities={})]
        kpis = compute_neo4j_kpis(results)
        assert kpis["neo4j_synced_rate"] == 0.0

    def test_returns_required_keys(self):
        """The returned dict must contain all required keys."""
        results = [_make_result("md_01", entities=_SAMPLE_ENTITIES)]
        kpis = compute_neo4j_kpis(results)
        for key in ("neo4j_synced_rate", "synced_count", "stored_count"):
            assert key in kpis, f"missing key: {key}"

    def test_synced_count_matches_docs_with_entities(self):
        """synced_count must equal the number of stored documents with entities."""
        results = [
            _make_result("md_01", entities=_SAMPLE_ENTITIES),
            _make_result("md_02", entities={}),
            _make_result("md_03", entities={"Concept": ["RAG"]}),
        ]
        kpis = compute_neo4j_kpis(results)
        assert kpis["synced_count"] == 2
        assert kpis["stored_count"] == 3

    def test_empty_input_returns_zero(self):
        """If the input list is empty, rate = 0.0."""
        kpis = compute_neo4j_kpis([])
        assert kpis["neo4j_synced_rate"] == 0.0
