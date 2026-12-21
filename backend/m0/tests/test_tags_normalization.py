"""
TDD: improve tags_f1 — Korean/English synonym normalization
Current avg_tags_f1 = 0.424 → target 0.60

Problem:
  normalize_text('트랜스포머') != normalize_text('Transformer')
  → tags the pipeline outputs in English do not match the golden Korean tags

This file checks the normalize_text extension + cross-language behavior of compute_tags_metrics.
"""

import sys
import pathlib
import pytest

# run_eval is under tests/eval/, so access it through sys.path
sys.path.insert(0, str(pathlib.Path(__file__).parent / "eval"))
from run_eval import normalize_text, compute_tags_metrics  # noqa: E402


# ─────────────────────────────────────────────────────────────────────────────
# normalize_text unit tests (RED: the asserts below currently fail)
# ─────────────────────────────────────────────────────────────────────────────


class TestNormalizeTextAliases:
    """Korean/English synonym pairs must normalize to the same canonical value."""

    def test_transformer_korean_english(self):
        # Currently: '트랜스포머' != 'transformer'  →  RED
        assert normalize_text("트랜스포머") == normalize_text("Transformer")

    def test_pretraining_korean_english(self):
        # Currently: '사전학습' != 'pretraining'  →  RED
        assert normalize_text("사전학습") == normalize_text("Pre-training")

    def test_knowledge_management_ko_en(self):
        # Currently: '지식관리' != 'knowledgemanagement'  →  RED
        assert normalize_text("지식관리") == normalize_text("Knowledge Management")

    def test_vector_db_ko_en(self):
        # Currently: '벡터db' != 'vectordatabase'  →  RED
        assert normalize_text("벡터DB") == normalize_text("Vector Database")

    def test_ai_agent_full_vs_short(self):
        # Currently: 'aiagent' != 'agent'  →  RED
        assert normalize_text("AI Agent") == normalize_text("Agent")

    def test_embedding_ko_en(self):
        assert normalize_text("임베딩") == normalize_text("Embedding")

    def test_architecture_ko_en(self):
        assert normalize_text("아키텍처") == normalize_text("Architecture")

    def test_personal_info_short_vs_full(self):
        # '개인정보' ⊂ '개인정보보호' — same canonical value
        assert normalize_text("개인정보") == normalize_text("개인정보보호")

    def test_retrospective_ko_short_vs_full(self):
        # '회고' ⊂ '프로젝트 회고'
        assert normalize_text("회고") == normalize_text("프로젝트 회고")

    def test_dev_environment_ko_variants(self):
        # '개발환경' ↔ '개발 환경 설정'
        assert normalize_text("개발환경") == normalize_text("개발 환경 설정")


# ─────────────────────────────────────────────────────────────────────────────
# compute_tags_metrics cross-language F1 tests
# ─────────────────────────────────────────────────────────────────────────────


class TestComputeTagsMetricsCrossLanguage:

    def test_korean_golden_english_actual_f1_nonzero(self):
        """Golden Korean, actual English synonyms → F1 > 0."""
        recall, prec = compute_tags_metrics(
            ["트랜스포머", "사전학습"],
            ["Transformer", "Pre-training"],
        )
        f1 = 2 * recall * prec / (recall + prec) if recall + prec else 0
        assert f1 > 0  # RED: currently f1 = 0

    def test_pptx01_scenario_f1_gte_50(self):
        """pptx_01 representative scenario: mixed Korean/English golden vs English actual, F1 ≥ 0.5."""
        golden = ["KMS", "LangGraph", "AI Agent", "지식관리", "RAG", "벡터DB"]
        actual = ["AI", "LLM", "Knowledge Management", "Agent", "RAG", "Vector Database", "KMS"]
        recall, prec = compute_tags_metrics(golden, actual)
        f1 = 2 * recall * prec / (recall + prec) if recall + prec else 0
        assert f1 >= 0.5  # RED: currently ~0.28

    def test_md01_transformer_scenario(self):
        """md_01 representative scenario: golden 트랜스포머/사전학습 vs actual Transformer/Pre-training."""
        golden = ["LLM", "트랜스포머", "Attention", "NLP", "사전학습"]
        actual = ["LLM", "Transformer", "Attention", "NLP", "Pre-training", "AI"]
        recall, prec = compute_tags_metrics(golden, actual)
        f1 = 2 * recall * prec / (recall + prec) if recall + prec else 0
        assert f1 >= 0.8  # RED: currently 0.571 (3/5 matching)

    def test_md04_personal_info_scenario(self):
        """md_04 representative scenario: golden '개인정보' vs actual '개인정보보호'."""
        golden = ["보안정책", "개인정보", "접근통제", "ISMS-P"]
        actual = ["보안정책", "개인정보보호", "접근통제", "ISMS-P"]
        recall, prec = compute_tags_metrics(golden, actual)
        f1 = 2 * recall * prec / (recall + prec) if recall + prec else 0
        assert f1 == 1.0  # RED: currently f1 = 0.857 (3/4)


# ─────────────────────────────────────────────────────────────────────────────
# Compound tag substring matching tests
# ─────────────────────────────────────────────────────────────────────────────


class TestCompoundTagSubstringMatching:
    """When the pipeline produces compound tags, they must match atomic golden tags."""

    def test_rest_api_matches_rest(self):
        """'REST API' ⊇ 'REST' → match."""
        recall, prec = compute_tags_metrics(["REST"], ["REST API"])
        f1 = 2 * recall * prec / (recall + prec) if recall + prec else 0
        assert f1 > 0  # RED: currently 0

    def test_semantic_search_matches_search(self):
        """'시맨틱 검색' ⊇ '검색' → match."""
        recall, prec = compute_tags_metrics(["검색"], ["시맨틱 검색"])
        f1 = 2 * recall * prec / (recall + prec) if recall + prec else 0
        assert f1 > 0  # RED: currently 0

    def test_jwt_auth_matches_jwt(self):
        """'JWT 인증' ⊇ 'JWT' → match."""
        recall, prec = compute_tags_metrics(["JWT"], ["JWT 인증"])
        f1 = 2 * recall * prec / (recall + prec) if recall + prec else 0
        assert f1 > 0  # RED: currently 0

    def test_kpt_retrospective_matches_retrospective(self):
        """'KPT 회고' ⊇ '회고' → match."""
        recall, prec = compute_tags_metrics(["회고"], ["KPT 회고"])
        f1 = 2 * recall * prec / (recall + prec) if recall + prec else 0
        assert f1 > 0  # RED: currently 0

    def test_md03_rest_api_scenario_f1_gte_70(self):
        """md_03 REST API reference: compound actual vs atomic golden, F1 ≥ 0.70."""
        golden = ["API", "REST", "JWT", "인증", "문서관리", "검색", "웹훅", "페이지네이션"]
        actual = ["REST API", "API 레퍼런스", "문서 관리", "시맨틱 검색", "JWT 인증", "웹훅", "Rate Limiting", "HTTP Status Code"]
        recall, prec = compute_tags_metrics(golden, actual)
        f1 = 2 * recall * prec / (recall + prec) if recall + prec else 0
        assert f1 >= 0.70  # RED: currently 0.25

    def test_short_tag_no_false_match(self):
        """No substring matching for tags of 2 characters or fewer — prevents false positives."""
        # 'AI' (2 characters) must not match 'RLHF' as a substring
        recall, prec = compute_tags_metrics(["AI"], ["RLHF", "Docker"])
        f1 = 2 * recall * prec / (recall + prec) if recall + prec else 0
        assert f1 == 0.0  # 'ai' ⊄ 'rlhf', 'ai' ⊄ 'docker'
