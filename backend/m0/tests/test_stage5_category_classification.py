"""
TDD Cycle P2: fix Stage 5 category misclassification

Problem:
  - md_06 (RAG system design): the LLM classifies it as "아키텍처" → golden expects "AI_ML"
  - pdf_03 (SQM search quality metrics): the LLM returns "코딩품질관리", which is not in VALID_CATEGORIES
    → triggers HITL in the Stage 5b rule check → lowers completion_rate

Root cause:
  - The LLM tends to classify documents containing the keyword "설계 (design)" as "아키텍처"
  - It does not recognize "search quality" documents as ML/AI
  - SQM/search quality metrics belong to AI_ML, but the LLM confuses them with coding quality

Solution:
  1. Add _disambiguate_category() — corrects the LLM classification using RAG/ML signals
  2. State "RAG system design" and "search quality metrics" explicitly in the AI_ML category definition
  3. Apply the correction function to the LLM result in the Stage 5 pipeline

Target functions:
  - app.pipeline.stage5_metadata_agent._disambiguate_category()  [new]
  - the path in stage5_metadata() that applies the category correction
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.pipeline.stage5_metadata_agent import (
    _disambiguate_category,
    stage5_metadata,
)


# ────────────────────────────────────────────────────────────────
# Unit: _disambiguate_category()
# ────────────────────────────────────────────────────────────────


class TestDisambiguateCategory:
    """Unit tests for the LLM misclassification correction function."""

    # ── md_06 scenario ───────────────────────────────────────────

    def test_rag_system_design_reclassified_to_ai_ml(self):
        """
        md_06 scenario:
        The LLM classified it as '아키텍처' but there are RAG signals → corrected to AI_ML
        """
        result = _disambiguate_category(
            llm_category="아키텍처",
            title="RAG 시스템 설계 가이드",
            tags=["RAG", "벡터DB", "임베딩", "LLM", "청크"],
            markdown=(
                "# RAG 시스템 설계 가이드\n\n"
                "RAG(Retrieval-Augmented Generation)는 외부 지식 베이스를 "
                "검색해 LLM 응답 품질을 높이는 기술이다.\n"
                "pgvector를 활용한 벡터 검색 파이프라인을 설계한다.\n"
            ),
        )
        assert result == "AI_ML", (
            "a RAG document must be corrected to AI_ML even if it is classified as '아키텍처'"
        )

    def test_rag_in_tags_only_not_reclassified(self):
        """
        No correction when RAG appears only in the tags and the title has no AI_ML signal.
        Title-only check: prevents over-correction caused by technical terms in tags/body.
        """
        result = _disambiguate_category(
            llm_category="아키텍처",
            title="사내 검색 시스템 구축 방안",
            tags=["RAG", "Elasticsearch", "LLM"],
            markdown="# 검색 시스템 구축\n검색 인프라 설계 문서입니다.",
        )
        assert result == "아키텍처"

    def test_embedding_design_doc_reclassified(self):
        """Embedding design documents are also corrected to AI_ML."""
        result = _disambiguate_category(
            llm_category="아키텍처",
            title="임베딩 파이프라인 아키텍처",
            tags=["임베딩", "벡터검색", "pgvector"],
            markdown="# 임베딩 파이프라인\n텍스트를 벡터로 변환해 pgvector에 저장한다.",
        )
        assert result == "AI_ML"

    # ── pdf_03 scenario ──────────────────────────────────────────

    def test_sqm_invalid_category_reclassified_to_ai_ml(self):
        """
        pdf_03 scenario:
        The LLM returns '코딩품질관리', which is not in VALID_CATEGORIES + there are search quality signals
        → corrected to AI_ML
        """
        result = _disambiguate_category(
            llm_category="코딩품질관리",
            title="좋은 검색을 판단하는 지표, SQM",
            tags=["검색 품질", "Precision", "Recall", "NDCG", "MRR"],
            markdown=(
                "# 좋은 검색을 판단하는 지표, SQM\n\n"
                "Search Quality Metrics(SQM)는 검색 엔진의 품질을 측정하는 지표다.\n"
                "Precision@k, Recall@k, NDCG, MRR 등이 대표적인 지표이다.\n"
            ),
        )
        assert result == "AI_ML", (
            "a search quality metrics (SQM) document must be corrected to AI_ML"
        )

    def test_search_quality_metrics_reclassified(self):
        """AI_ML when search quality metric keywords (Precision@k, NDCG etc.) are present."""
        result = _disambiguate_category(
            llm_category="기타",
            title="검색 랭킹 품질 평가",
            tags=["NDCG", "검색", "랭킹 알고리즘"],
            markdown="NDCG(Normalized Discounted Cumulative Gain)는 검색 품질 지표다.",
        )
        assert result == "AI_ML"

    def test_mlops_doc_reclassified_from_invalid_category(self):
        """AI_ML when an MLOps document is classified into an invalid category."""
        result = _disambiguate_category(
            llm_category="개발운영",   # Not in VALID_CATEGORIES
            title="MLOps 파이프라인 운영 가이드",
            tags=["MLOps", "모델 배포", "모니터링"],
            markdown="# MLOps\n모델 학습부터 배포까지 자동화하는 방법론이다.",
        )
        assert result == "AI_ML"

    # ── Not subject to correction ────────────────────────────────

    def test_correct_ai_ml_category_unchanged(self):
        """No change if it is already AI_ML."""
        result = _disambiguate_category(
            llm_category="AI_ML",
            title="LLM 프롬프트 엔지니어링 가이드",
            tags=["LLM", "GPT", "프롬프트"],
            markdown="# LLM 프롬프트 엔지니어링",
        )
        assert result == "AI_ML"

    def test_pure_architecture_doc_unchanged(self):
        """A general architecture document without RAG/ML signals is not corrected."""
        result = _disambiguate_category(
            llm_category="아키텍처",
            title="마이크로서비스 아키텍처 패턴",
            tags=["마이크로서비스", "API Gateway", "서비스 메시", "MSA"],
            markdown=(
                "# 마이크로서비스 아키텍처\n"
                "각 서비스를 독립적으로 배포하는 아키텍처 패턴이다.\n"
                "API Gateway로 클라이언트 요청을 라우팅한다.\n"
            ),
        )
        assert result == "아키텍처"

    def test_security_doc_unchanged(self):
        """Security documents are not subject to correction."""
        result = _disambiguate_category(
            llm_category="보안",
            title="사내 네트워크 보안 정책",
            tags=["TLS", "방화벽", "VPN", "접근제어"],
            markdown="# 보안 정책\nTLS 1.3 이상 사용 필수.",
        )
        assert result == "보안"

    def test_invalid_category_without_ai_ml_signal_falls_back_to_etc(self):
        """An invalid category without AI/ML signals is corrected to '기타' (other)."""
        result = _disambiguate_category(
            llm_category="존재하지않는카테고리",
            title="사내 경비 처리 규정",
            tags=["경비", "회계", "비용 청구"],
            markdown="# 경비 처리 규정\n출장 경비 청구 절차를 안내합니다.",
        )
        assert result == "기타"

    def test_incident_report_with_pgvector_not_reclassified(self):
        """
        md_08 scenario:
        Even if pgvector appears in an incident report, it is not corrected when the title has no AI_ML signal.
        Past bug: a deployment document was misclassified as AI_ML because of body/tag keywords.
        """
        result = _disambiguate_category(
            llm_category="배포",
            title="장애 보고서 — 검색 서비스 응답 지연",
            tags=["pgvector", "HNSW", "장애 보고", "P95", "검색 API"],
            markdown=(
                "# 장애 보고서 — 검색 서비스 응답 지연\n\n"
                "pgvector HNSW 인덱스 미적용으로 인한 검색 API 응답 지연 장애.\n"
                "Grafana에서 벡터 검색 쿼리 5배 증가 확인.\n"
            ),
        )
        assert result == "배포", (
            "an incident report must keep the 배포 category even if pgvector appears in it"
        )


# ────────────────────────────────────────────────────────────────
# Integration: checks the correction path in stage5_metadata()
# ────────────────────────────────────────────────────────────────


class TestStage5CategoryIntegration:
    """stage5_metadata() integration tests — is an LLM misclassification corrected?"""

    @pytest.mark.asyncio
    async def test_md_06_rag_design_gets_ai_ml_after_correction(self):
        """
        md_06 scenario: the LLM returns '아키텍처'
        → corrected to 'AI_ML' by _disambiguate_category()
        → metadata["category"] == "AI_ML"
        """
        mock_response = MagicMock()
        mock_response.content = """{
            "title": "RAG 시스템 설계 가이드",
            "category": "아키텍처",
            "category_reasoning": "시스템 설계 문서로 판단",
            "category_alternatives": ["AI_ML"],
            "team": null,
            "author": null,
            "tags": ["RAG", "벡터DB", "임베딩", "LLM", "pgvector", "청크", "검색"],
            "entities": []
        }"""

        with patch(
            "app.pipeline.stage5_metadata_agent.call_gemini_quality",
            new_callable=AsyncMock,
            return_value=mock_response,
        ):
            state = {
                "doc_id": "md_06_test",
                "validated_markdown": (
                    "# RAG 시스템 설계 가이드\n\n"
                    "RAG(Retrieval-Augmented Generation)는 LLM에 외부 지식을 주입하는 기술이다.\n"
                    "pgvector를 사용해 임베딩 벡터를 저장하고 유사도 검색을 수행한다.\n"
                ),
                "chunks": [],
            }
            result = await stage5_metadata(state)

        assert result["metadata"]["category"] == "AI_ML", (
            "a RAG design document must be corrected to AI_ML even if the LLM returns '아키텍처'"
        )

    @pytest.mark.asyncio
    async def test_pdf_03_sqm_gets_ai_ml_after_correction(self):
        """
        pdf_03 scenario: the LLM returns the invalid '코딩품질관리'
        → corrected to 'AI_ML' by _disambiguate_category()
        → can pass without triggering HITL in the Stage 5b rule check
        """
        mock_response = MagicMock()
        mock_response.content = """{
            "title": "좋은 검색을 판단하는 지표, SQM",
            "category": "코딩품질관리",
            "category_reasoning": "코드 품질 측정 문서로 판단",
            "category_alternatives": ["AI_ML", "코드성능검증"],
            "team": null,
            "author": null,
            "tags": ["SQM", "검색 품질", "Precision", "Recall", "NDCG", "MRR", "랭킹"],
            "entities": []
        }"""

        with patch(
            "app.pipeline.stage5_metadata_agent.call_gemini_quality",
            new_callable=AsyncMock,
            return_value=mock_response,
        ):
            state = {
                "doc_id": "pdf_03_test",
                "validated_markdown": (
                    "# 좋은 검색을 판단하는 지표, SQM\n\n"
                    "Search Quality Metrics(SQM)는 검색 결과의 품질을 측정하는 지표다.\n"
                    "Precision@k, Recall@k, NDCG, MRR이 핵심 지표이다.\n"
                ),
                "chunks": [],
            }
            result = await stage5_metadata(state)

        assert result["metadata"]["category"] == "AI_ML", (
            "an SQM document must be corrected to AI_ML even if the LLM returns '코딩품질관리'"
        )
        assert result.get("category_is_new") is False, (
            "AI_ML is in VALID_CATEGORIES, so category_is_new must be False"
        )
