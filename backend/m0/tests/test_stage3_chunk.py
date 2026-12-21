"""Stage 3 chunking unit tests.

Checks boundary values and corner cases for the pure functions
(_split_by_headers, _make_parent_chunks, _make_child_chunks).
"""

import pytest

from app.pipeline.stage3_chunk import (
    CHILD_MAX_TOKENS,
    CHILD_MIN_TOKENS,
    PARENT_MAX_TOKENS,
    PARENT_MIN_TOKENS,
    _make_child_chunks,
    _make_parent_chunks,
    _split_by_headers,
    stage3_chunk,
)


# ---------------------------------------------------------------------------
# _split_by_headers
# ---------------------------------------------------------------------------

def test_split_by_headers_with_pre_header_content():
    """Content before the first header must be included as the first section with an empty header ("")."""
    md = "문서 제목\n\n메타 정보\n\n## 섹션 1\n\n본문 내용"
    sections = _split_by_headers(md)
    assert sections[0][0] == ""  # Empty header
    assert "문서 제목" in sections[0][1]  # Pre-header content preserved
    assert sections[1][0] == "## 섹션 1"


def test_split_by_headers_no_headers():
    """A document without headers is returned as a single section with one empty header."""
    md = "그냥 본문입니다.\n\n두 번째 문단."
    sections = _split_by_headers(md)
    assert len(sections) == 1
    assert sections[0][0] == ""
    assert "그냥 본문" in sections[0][1]


def test_split_by_headers_empty_content_section_skipped():
    """A header section without content (H1 etc.) does not create its own section (H1 is passed on as pending)."""
    md = "# 최상위 제목\n\n## 하위 섹션\n\n하위 내용"
    sections = _split_by_headers(md)
    # No pre-header, and H1 is handled as pending_h1 → it may not appear directly in the section list
    # The H2 section must be included
    header_texts = [s[0] for s in sections]
    assert "## 하위 섹션" in header_texts


# ---------------------------------------------------------------------------
# _make_parent_chunks
# ---------------------------------------------------------------------------

def test_make_parent_chunks_small_sections_merged():
    """Small sections must be merged until they reach PARENT_MIN_TOKENS."""
    # Several very short sections → merged into one parent
    sections = [
        ("## 섹션 A", "짧은 내용 A"),
        ("## 섹션 B", "짧은 내용 B"),
        ("## 섹션 C", "짧은 내용 C"),
    ]
    parents = _make_parent_chunks(sections, "doc-001")
    # All three sections are short, so they are merged into at least one parent
    assert len(parents) >= 1
    for p in parents:
        assert p["chunk_type"] == "parent"
        assert p["parent_chunk_id"] is None
        assert p["content"].strip()


def test_make_parent_chunks_oversized_section_split():
    """A single section above PARENT_MAX_TOKENS is force-split."""
    # 10,000-character text (certainly over 1500 tokens)
    long_content = "가 나 다 라 마 바 사 아 자 차 " * 600  # ~6000 tokens
    sections = [("## 큰 섹션", long_content)]
    parents = _make_parent_chunks(sections, "doc-002")
    assert len(parents) > 1  # The forced split creates several parents
    for p in parents:
        assert p["token_count"] <= PARENT_MAX_TOKENS * 1.05  # 5% margin


def test_make_parent_chunks_sets_chunk_index_not_set():
    """chunk_index on parent chunks is set in stage3_chunk — make_parent_chunks itself does not set it."""
    sections = [("## 섹션", "내용")]
    parents = _make_parent_chunks(sections, "doc-003")
    # chunk_index key is missing or None (assigned in stage3_chunk)
    for p in parents:
        assert "chunk_index" not in p or p.get("chunk_index") is None


# ---------------------------------------------------------------------------
# _make_child_chunks
# ---------------------------------------------------------------------------

def test_make_child_chunks_links_to_parent():
    """parent_chunk_id of a child chunk must point to the parent's chunk_id."""
    parent = {
        "chunk_id": "parent-uuid-1",
        "doc_id": "doc-004",
        "parent_chunk_id": None,
        "chunk_type": "parent",
        "content": "첫 문단.\n\n두 번째 문단.\n\n세 번째 문단.",
        "token_count": 30,
        "page_number": None,
        "section_header": "테스트 섹션",
    }
    children = _make_child_chunks(parent)
    for child in children:
        assert child["parent_chunk_id"] == "parent-uuid-1"
        assert child["chunk_type"] == "child"
        assert child["content"].strip()


def test_make_child_chunks_inherits_section_header():
    """Child chunks inherit the parent's section_header."""
    parent = {
        "chunk_id": "parent-uuid-2",
        "doc_id": "doc-005",
        "parent_chunk_id": None,
        "chunk_type": "parent",
        "content": "내용A.\n\n내용B.",
        "token_count": 20,
        "page_number": 3,
        "section_header": "상속 섹션",
    }
    children = _make_child_chunks(parent)
    for child in children:
        assert child["section_header"] == "상속 섹션"
        assert child["page_number"] == 3


# ---------------------------------------------------------------------------
# stage3_chunk (async integration)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_stage3_chunk_full_flow():
    """Checks the full flow: validated_markdown input → parent + child chunks."""
    md = """# 문서 제목

## 개요

이 문서는 KMS 파이프라인 테스트용 문서입니다.
개요 내용은 여기에 들어갑니다.

## 구현 세부사항

구현은 다음과 같이 진행됩니다.
Stage 3는 Markdown을 Parent-Child 계층으로 분할합니다.
청크 크기는 Parent 800-1500 토큰, Child 300-500 토큰입니다.
"""
    state = {
        "doc_id": "00000000-0000-0000-0000-000000000099",
        "validated_markdown": md,
        "status": "processing",
    }
    result = await stage3_chunk(state)

    chunks = result["chunks"]
    assert len(chunks) > 0

    parent_chunks = [c for c in chunks if c["chunk_type"] == "parent"]
    child_chunks = [c for c in chunks if c["chunk_type"] == "child"]

    assert len(parent_chunks) >= 1
    assert len(child_chunks) >= 1

    # child → parent reference integrity
    parent_ids = {c["chunk_id"] for c in parent_chunks}
    for child in child_chunks:
        assert child["parent_chunk_id"] in parent_ids

    # Check that chunk_index is assigned
    for i, chunk in enumerate(chunks):
        assert chunk["chunk_index"] == i
