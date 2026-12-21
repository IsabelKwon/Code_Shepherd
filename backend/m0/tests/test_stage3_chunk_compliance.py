"""
TDD Cycle P4: improve Stage 3 child chunk size compliance

Problem:
  - About 7.4% of child chunks fall outside the 100–1500 token range (currently 92.6%)
  - Target: compliance_rate ≥ 95%

Cause:
  When _make_child_chunks() splits by paragraph, a small last paragraph
  creates a child of fewer than 100 tokens.

  Example: paragraph A (490 tok) + paragraph B (60 tok) = 550 > CHILD_MAX_TOKENS(500)
  → child 1: 490 tok, child 2: 60 tok ← non-compliant!

  Additional cause: a header line ("## Section") is split off as its own paragraph, cannot
  attach to the trailing paragraph, and the buffer is flushed while still small.

Solution:
  Before _make_child_chunks() returns, add a _merge_small_children() post-processing step
  that merges children under 100 tokens into a neighboring child.

Targets:
  - app.pipeline.stage3_chunk._make_child_chunks()
  - app.pipeline.stage3_chunk._merge_small_children()  [new]
"""

import pytest
from unittest.mock import patch

from app.pipeline.stage3_chunk import (
    _make_child_chunks,
    stage3_chunk,
)

CHILD_COMPLIANCE_MIN = 100
CHILD_COMPLIANCE_MAX = 1500


def _make_parent(content: str, doc_id: str = "test_doc") -> dict:
    return {
        "chunk_id": "parent-001",
        "doc_id": doc_id,
        "parent_chunk_id": None,
        "chunk_type": "parent",
        "content": content,
        "token_count": 500,
        "page_number": None,
        "section_header": "테스트 섹션",
    }


# ────────────────────────────────────────────────────────────────
# Unit: _make_child_chunks() — compliance checks
# ────────────────────────────────────────────────────────────────


class TestChildChunkCompliance:
    """Child chunk token range compliance tests."""

    def test_small_trailing_para_not_left_as_tiny_child(self):
        """
        P4 main scenario:
        When a 490 tok paragraph + 60 tok paragraph → 550 > CHILD_MAX_TOKENS(500) is split,
        there must be no 60 tok child → it must be merged into the previous child.
        """
        call_seq = iter([490, 60])

        def mock_tokens(text: str) -> int:
            try:
                return next(call_seq)
            except StopIteration:
                return 10

        content = "대용량 단락 본문.\n\n작은 trailing 단락."
        parent = _make_parent(content)

        with patch("app.pipeline.stage3_chunk._count_tokens", side_effect=mock_tokens):
            children = _make_child_chunks(parent)

        token_counts = [c["token_count"] for c in children]
        assert all(t >= CHILD_COMPLIANCE_MIN for t in token_counts), (
            f"child under 100 tokens found: {token_counts}"
        )

    def test_two_tiny_paras_merged_into_one_child(self):
        """
        Two very small paragraphs (40 tok each) must not become separate children
        but be merged into one combined child.
        """
        call_seq = iter([40, 40])

        def mock_tokens(text: str) -> int:
            try:
                return next(call_seq)
            except StopIteration:
                return 10

        content = "짧은 단락 A.\n\n짧은 단락 B."
        parent = _make_parent(content)

        with patch("app.pipeline.stage3_chunk._count_tokens", side_effect=mock_tokens):
            children = _make_child_chunks(parent)

        assert len(children) == 1, (
            f"2 small paragraphs must be merged into 1 child: {len(children)} created"
        )
        assert children[0]["token_count"] == 80

    def test_normal_sized_children_unchanged(self):
        """
        Children of normal size (200–300 tok) are kept as-is without merging.
        """
        call_seq = iter([200, 250, 200])

        def mock_tokens(text: str) -> int:
            try:
                return next(call_seq)
            except StopIteration:
                return 10

        content = "단락 A.\n\n단락 B.\n\n단락 C."
        parent = _make_parent(content)

        with patch("app.pipeline.stage3_chunk._count_tokens", side_effect=mock_tokens):
            children = _make_child_chunks(parent)

        # 200+250=450 ≤ 500 → child1, 200 → child2
        assert len(children) == 2
        assert all(t >= CHILD_COMPLIANCE_MIN for t in [c["token_count"] for c in children])

    def test_single_para_child_below_compliance_still_returned(self):
        """
        With only a single paragraph there is no previous child, so merging is impossible.
        It is returned as a single child; in this case the parent itself is small.
        (This belongs to a parent-level fix, so it is allowed at the child level)
        """
        call_seq = iter([50])

        def mock_tokens(text: str) -> int:
            try:
                return next(call_seq)
            except StopIteration:
                return 10

        content = "짧은 단일 단락."
        parent = _make_parent(content)

        with patch("app.pipeline.stage3_chunk._count_tokens", side_effect=mock_tokens):
            children = _make_child_chunks(parent)

        # Single child: nothing to merge with, so return it as-is
        assert len(children) == 1

    def test_header_line_plus_content_not_split_as_tiny_header(self):
        """
        When a header line ("## section name") is split off as its own paragraph
        and then combined with trailing content, no tiny child may be created.
        """
        # Header (3 tok) + large content (470 tok) + another paragraph (60 tok)
        call_seq = iter([3, 470, 60])

        def mock_tokens(text: str) -> int:
            try:
                return next(call_seq)
            except StopIteration:
                return 10

        content = "## 섹션 제목\n\n긴 본문 내용.\n\ntrailing 단락."
        parent = _make_parent(content)

        with patch("app.pipeline.stage3_chunk._count_tokens", side_effect=mock_tokens):
            children = _make_child_chunks(parent)

        token_counts = [c["token_count"] for c in children]
        non_compliant = [t for t in token_counts if t < CHILD_COMPLIANCE_MIN]
        assert not non_compliant, (
            f"child under 100 tokens found in the header+body split case: {token_counts}"
        )

    def test_all_children_below_compliance_max(self):
        """
        Child chunks must not exceed CHILD_COMPLIANCE_MAX (1500 tokens).
        The parent itself is already ≤ 1500, so a violation is practically impossible.
        """
        call_seq = iter([400, 400, 300])

        def mock_tokens(text: str) -> int:
            try:
                return next(call_seq)
            except StopIteration:
                return 10

        content = "단락 A.\n\n단락 B.\n\n단락 C."
        parent = _make_parent(content)

        with patch("app.pipeline.stage3_chunk._count_tokens", side_effect=mock_tokens):
            children = _make_child_chunks(parent)

        for c in children:
            assert c["token_count"] <= CHILD_COMPLIANCE_MAX, (
                f"child over 1500 tokens found: {c['token_count']}"
            )

    def test_child_inherits_parent_metadata(self):
        """doc_id, parent_chunk_id and chunk_type stay correct after merging."""
        call_seq = iter([490, 60])

        def mock_tokens(text: str) -> int:
            try:
                return next(call_seq)
            except StopIteration:
                return 10

        content = "긴 단락.\n\n짧은 단락."
        parent = _make_parent(content, doc_id="doc_abc")

        with patch("app.pipeline.stage3_chunk._count_tokens", side_effect=mock_tokens):
            children = _make_child_chunks(parent)

        for c in children:
            assert c["doc_id"] == "doc_abc"
            assert c["parent_chunk_id"] == "parent-001"
            assert c["chunk_type"] == "child"


# ────────────────────────────────────────────────────────────────
# Integration: stage3_chunk() node integration tests
# ────────────────────────────────────────────────────────────────


class TestStage3ChunkIntegration:
    """stage3_chunk() LangGraph node integration tests."""

    @pytest.mark.asyncio
    async def test_md03_like_short_doc_compliance(self):
        """
        md_03 scenario: a Markdown document with several short sections.
        Every child chunk must be within the 100–1500 token range.
        """
        markdown = (
            "# 온보딩 가이드\n\n"
            "## 개요\n\n"
            "이 문서는 신입 직원을 위한 온보딩 가이드입니다. " * 20
            + "\n\n"
            "## 필수 준비 사항\n\n"
            "노트북 설정, 계정 생성, 사내 시스템 접근 권한을 신청합니다. " * 20
            + "\n\n"
            "## 첫 주 일정\n\n"
            "첫 주에는 팀 소개와 업무 환경 파악에 집중합니다. " * 15
            + "\n\n"
            "참고 사항: 궁금한 점은 HR에 문의하세요.\n"
        )
        state = {"doc_id": "md_03_test", "validated_markdown": markdown}
        result = await stage3_chunk(state)

        child_chunks = [c for c in result["chunks"] if c["chunk_type"] == "child"]
        assert child_chunks, "at least 1 child chunk must be created"

        non_compliant = [
            c for c in child_chunks
            if not (CHILD_COMPLIANCE_MIN <= c["token_count"] <= CHILD_COMPLIANCE_MAX)
        ]
        assert not non_compliant, (
            f"non-compliant child chunks: "
            f"{[(c['token_count'], c['content'][:30]) for c in non_compliant]}"
        )

    @pytest.mark.asyncio
    async def test_pptx_like_slide_doc_compliance(self):
        """
        pptx_01 scenario: a slide-based document with short sections.
        Each slide becomes its own section, which can create small children.
        """
        markdown = (
            "# 프로젝트 현황 보고\n\n"
            "## 슬라이드 1: 프로젝트 개요\n\n"
            "2024년 Q4 KMS 플랫폼 구축 프로젝트입니다. " * 15
            + "\n\n"
            "## 슬라이드 2: 진행 현황\n\n"
            "현재 Module 0~3 개발이 완료되었습니다. " * 15
            + "\n\n"
            "## 슬라이드 3: 다음 단계\n\n"
            "Module 4, 5 개발 및 통합 테스트를 진행합니다. " * 15
            + "\n\n"
            "## 슬라이드 4: 요약\n\n"
            "일정 내 완료 예정입니다.\n"
        )
        state = {"doc_id": "pptx_01_test", "validated_markdown": markdown}
        result = await stage3_chunk(state)

        child_chunks = [c for c in result["chunks"] if c["chunk_type"] == "child"]
        assert child_chunks, "at least 1 child chunk must be created"

        non_compliant = [
            c for c in child_chunks
            if not (CHILD_COMPLIANCE_MIN <= c["token_count"] <= CHILD_COMPLIANCE_MAX)
        ]
        assert not non_compliant, (
            f"non-compliant child chunks: "
            f"{[(c['token_count'], c['content'][:30]) for c in non_compliant]}"
        )
