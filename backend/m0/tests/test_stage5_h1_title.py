"""
TDD: Stage 5 metadata agent — H1 heading title extraction tests

The _extract_h1_title(markdown) function:
- returns the first # H1 as the title
- returns None if there is no H1
- ignores ## H2
- handles empty and whitespace-only documents
- handles no text after # (an empty H1)

_extract_metadata_with_h1_override():
- overrides the title returned by the LLM with the H1 when there is one
- keeps the LLM title when there is no H1
"""

import pytest

from app.pipeline.stage5_metadata_agent import _extract_h1_title


class TestExtractH1Title:
    def test_returns_h1_text(self):
        md = "# 대규모 언어 모델(LLM) 기술 개요\n\n본문 내용"
        assert _extract_h1_title(md) == "대규모 언어 모델(LLM) 기술 개요"

    def test_returns_first_h1_when_multiple(self):
        md = "# 첫 번째 제목\n\n## 섹션\n\n# 두 번째 제목"
        assert _extract_h1_title(md) == "첫 번째 제목"

    def test_ignores_h2_and_below(self):
        md = "## 섹션 제목\n\n### 소제목\n\n본문"
        assert _extract_h1_title(md) is None

    def test_returns_none_for_empty_string(self):
        assert _extract_h1_title("") is None

    def test_returns_none_for_whitespace_only(self):
        assert _extract_h1_title("   \n\n   ") is None

    def test_returns_none_for_no_headings(self):
        md = "그냥 본문입니다.\n두 번째 줄."
        assert _extract_h1_title(md) is None

    def test_strips_surrounding_whitespace_from_title(self):
        md = "#   공백이 있는 제목   \n\n본문"
        assert _extract_h1_title(md) == "공백이 있는 제목"

    def test_returns_none_for_empty_h1(self):
        md = "#\n\n본문"
        assert _extract_h1_title(md) is None

    def test_h1_with_inline_code(self):
        md = "# REST API `레퍼런스`\n\n본문"
        assert _extract_h1_title(md) == "REST API `레퍼런스`"

    def test_h1_not_at_start_of_file(self):
        """Extracts the H1 even if it is not on the first line"""
        md = "---\nfront matter\n---\n\n# 문서 제목\n\n본문"
        assert _extract_h1_title(md) == "문서 제목"
