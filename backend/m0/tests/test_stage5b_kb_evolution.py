"""
TDD Cycle P1: strengthen Stage 5b KB Evolution HITL detection

Problem:
  - hitl_02 (guide to quantum-computing-based encryption) is classified as "보안" in Stage 5
  - category_is_new=False, so the KB Evolution branch of Stage 5b is not triggered
  - Result: HITL Recall FN=1, detection rate 66.7% (target ≥ 80%)

Goal:
  - Regardless of category_is_new, Stage 5b triggers the KB Evolution HITL when it finds
    new technology domain keywords in the document content (tags/title/markdown).
  - Keywords: 양자컴퓨팅, 양자 컴퓨팅 (quantum computing), Post-Quantum, PQC, QKD, 블록체인 (blockchain), Web3,
            뇌-컴퓨터 인터페이스 (brain-computer interface), BCI, metaverse domain classification etc.

Target functions:
  - app.pipeline.stage5b_metadata_validate_agent.detect_emerging_domain_keywords()
  - the KB Evolution branch logic of stage5b_metadata_validate()
"""

import pytest

from app.pipeline.stage5b_metadata_validate_agent import (
    detect_emerging_domain_keywords,
    stage5b_metadata_validate,
)

# ────────────────────────────────────────────────────────────────
# Unit: detect_emerging_domain_keywords()
# ────────────────────────────────────────────────────────────────

class TestDetectEmergingDomainKeywords:
    """Function that detects new domain keywords."""

    def test_detects_quantum_computing_korean(self):
        """Detects the keyword '양자컴퓨팅' (quantum computing)."""
        assert detect_emerging_domain_keywords(
            title="양자컴퓨팅 기반 암호화 기술 가이드",
            tags=["양자컴퓨팅", "QKD", "Post-Quantum"],
            markdown="양자컴퓨팅은 기존 RSA 암호를 무력화할 수 있다.",
        ) is True

    def test_detects_pqc_keyword(self):
        """Detects the keywords 'Post-Quantum' and 'PQC'."""
        assert detect_emerging_domain_keywords(
            title="PQC 표준화 동향",
            tags=["PQC", "NIST"],
            markdown="Post-Quantum Cryptography(PQC)는 양자 내성 암호화 기술이다.",
        ) is True

    def test_detects_qkd_keyword(self):
        """Detects the keyword 'QKD'."""
        assert detect_emerging_domain_keywords(
            title="QKD 보안 프로토콜",
            tags=["QKD"],
            markdown="QKD(양자 키 분배)는 BB84 프로토콜을 사용한다.",
        ) is True

    def test_no_false_positive_for_regular_security_doc(self):
        """A general security document is not detected as a new domain."""
        assert detect_emerging_domain_keywords(
            title="사내 네트워크 보안 정책",
            tags=["TLS", "방화벽", "VPN"],
            markdown="모든 데이터 전송은 TLS 1.3 이상을 사용한다.",
        ) is False

    def test_no_false_positive_for_ai_ml_doc(self):
        """An AI/ML document is not detected as a new domain."""
        assert detect_emerging_domain_keywords(
            title="RAG 시스템 설계 가이드",
            tags=["RAG", "LLM", "벡터DB"],
            markdown="RAG는 Retrieval-Augmented Generation의 약자다.",
        ) is False

    def test_detects_keyword_in_tags_only(self):
        """Detected when it appears in the tags even if not in the title/markdown."""
        assert detect_emerging_domain_keywords(
            title="신기술 동향 보고서",
            tags=["PQC", "CRYSTALS-Kyber"],
            markdown="최신 암호화 기술 동향을 정리한 문서이다.",
        ) is True

    def test_detects_quantum_with_space(self):
        """Also detects '양자 컴퓨팅' (the form with a space)."""
        assert detect_emerging_domain_keywords(
            title="양자 컴퓨팅 입문",
            tags=["보안"],
            markdown="양자 컴퓨팅은 전통적인 컴퓨팅과 다른 원리로 작동한다.",
        ) is True


# ────────────────────────────────────────────────────────────────
# Integration: stage5b_metadata_validate() KB Evolution branch
# ────────────────────────────────────────────────────────────────

class TestStage5bKbEvolutionHitl:
    """stage5b triggers HITL on new domain keywords even when category_is_new=False."""

    @pytest.mark.asyncio
    async def test_hitl_triggered_for_quantum_doc_even_if_category_is_not_new(self):
        """
        hitl_02 scenario:
        - Stage5 classifies it as category='보안' (an existing category) → category_is_new=False
        - but the content/tags contain the keywords '양자컴퓨팅', 'PQC', 'QKD'
        - Stage5b must trigger HITL.
        """
        import os
        os.environ["USE_MOCK_LLM"] = "true"

        state = {
            "doc_id": "hitl_02_test",
            "metadata": {
                "title": "양자컴퓨팅 기반 암호화 기술 가이드",
                "category": "보안",
                "tags": ["양자컴퓨팅", "QKD", "Post-Quantum", "암호화"],
            },
            "validated_markdown": (
                "# 양자컴퓨팅 기반 암호화 기술 가이드\n\n"
                "양자컴퓨팅(Quantum Computing)은 기존 RSA/ECC 암호화를 무력화할 수 있다.\n"
                "Post-Quantum Cryptography(PQC)는 이에 대응하는 차세대 암호 표준이다.\n"
                "QKD(양자 키 분배)는 BB84 프로토콜로 절대 안전한 키 교환을 실현한다.\n"
                "NIST는 CRYSTALS-Kyber, CRYSTALS-Dilithium을 PQC 표준으로 선정했다.\n"
            ),
            "neo4j_entities": [{"name": "CRYSTALS-Kyber"}, {"name": "BB84"}],
            "category_is_new": False,       # Stage5 classifies it into an existing category
            "category_reasoning": "",
            "category_alternatives": [],
        }

        result = await stage5b_metadata_validate(state)

        assert result["hitl_required"] is True, (
            "a document with quantum computing domain keywords must trigger HITL even if category_is_new=False"
        )
        assert result["status"] == "hitl_pending"
        assert any("양자" in issue or "KB Evolution" in issue or "신규 도메인" in issue
                   for issue in result["metadata_issues"]), (
            "issues must contain the reason for the new domain detection"
        )

    @pytest.mark.asyncio
    async def test_normal_security_doc_not_triggered(self):
        """A general security document must not trigger the KB Evolution HITL."""
        import os
        os.environ["USE_MOCK_LLM"] = "true"

        state = {
            "doc_id": "security_normal",
            "metadata": {
                "title": "사내 네트워크 보안 정책",
                "category": "보안",
                "tags": ["TLS", "방화벽", "VPN", "접근제어"],
            },
            "validated_markdown": (
                "# 사내 네트워크 보안 정책\n\n"
                "모든 데이터 전송은 TLS 1.3 이상을 사용한다.\n"
                "방화벽은 인바운드 트래픽을 엄격히 제한한다.\n"
                "VPN을 통해 원격 접속 시 MFA를 적용한다.\n"
            ),
            "neo4j_entities": [{"name": "TLS"}, {"name": "VPN"}],
            "category_is_new": False,
            "category_reasoning": "",
            "category_alternatives": [],
        }

        result = await stage5b_metadata_validate(state)

        assert result.get("hitl_required", False) is False, (
            "a normal security document must not trigger KB Evolution HITL"
        )
