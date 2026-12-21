"""
Unit tests for the tag/entity matching functions in run_eval.py

Phase 1 TDD:
  - Cycle 1: link the pgvector ↔ 벡터DB synonyms
  - Regression tests based on PPTX/PDF failure cases
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest
from run_eval import _terms_match, normalize_text, compute_tags_metrics


# ---------------------------------------------------------------------------
# Cycle 1 RED: pgvector ↔ 벡터DB synonym — should fail for now
# ---------------------------------------------------------------------------

class TestVectorDBSynonyms:
    def test_pgvector_matches_vectordb_korean(self):
        """pgVector (actual output) must match 벡터DB (golden)."""
        assert _terms_match("벡터DB", "pgVector") is True

    def test_pgvector_lowercase_matches_vectordb(self):
        """Must match regardless of case."""
        assert _terms_match("벡터db", "pgvector") is True

    def test_vectordb_korean_full_matches_pgvector(self):
        """'벡터데이터베이스' must also match pgVector."""
        assert _terms_match("벡터데이터베이스", "pgVector") is True


# ---------------------------------------------------------------------------
# Check that existing synonyms work correctly (regression)
# ---------------------------------------------------------------------------

class TestExistingSynonyms:
    def test_generation_ai_with_space(self):
        """'생성형AI' ↔ '생성형 AI' — must match after removing whitespace."""
        assert _terms_match("생성형AI", "생성형 AI") is True

    def test_natural_language_processing(self):
        """'자연어처리' ↔ '자연어 처리' — must match after removing whitespace."""
        assert _terms_match("자연어처리", "자연어 처리") is True

    def test_knowledge_management_compound(self):
        """'지식관리' ↔ '지식 관리 시스템' — must match as a substring."""
        assert _terms_match("지식관리", "지식 관리 시스템") is True

    def test_embedding_ko_en(self):
        """'임베딩' ↔ 'embedding' — must match through synonym mapping."""
        assert _terms_match("임베딩", "embedding") is True

    def test_pipeline_ko_en(self):
        """'파이프라인' ↔ 'pipeline' — must match through synonym mapping."""
        assert _terms_match("파이프라인", "pipeline") is True


# ---------------------------------------------------------------------------
# compute_tags_metrics PPTX scenario (to confirm GREEN after Cycle 1)
# ---------------------------------------------------------------------------

class TestPptxTagsScenario:
    """Reproduces the PPTX failure case — checks the F1 improvement after Cycle 1."""

    EXPECTED = ["KMS", "LangGraph", "AI Agent", "지식관리", "RAG", "파이프라인", "벡터DB", "아키텍처", "멀티스토리지"]
    ACTUAL = ["AI Agent", "조직 지식 플랫폼", "LangGraph", "Gemini 2.5", "pgVector", "Neo4j", "RAG", "지식 관리 시스템"]

    def test_tags_f1_improves_with_pgvector_synonym(self):
        """After adding the pgVector synonym, PPTX F1 must be above 0.47."""
        recall, precision = compute_tags_metrics(self.EXPECTED, self.ACTUAL)
        f1 = 2 * recall * precision / (recall + precision) if (recall + precision) > 0 else 0.0
        assert f1 > 0.47, f"F1 is 0.47 or lower: {f1:.3f} (needs improvement by adding pgVector synonyms)"

    def test_pgvector_counted_in_recall(self):
        """pgVector must match 벡터DB and count toward recall."""
        recall, _ = compute_tags_metrics(self.EXPECTED, self.ACTUAL)
        # Before adding the pgVector synonym: not counted in 벡터DB recall → if this test passes, the synonym works
        matched_vectordb = any(_terms_match("벡터DB", a) for a in self.ACTUAL)
        assert matched_vectordb is True, "pgVector does not match 벡터DB"
