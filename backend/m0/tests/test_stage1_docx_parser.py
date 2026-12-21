"""
test_stage1_docx_parser.py — unit tests for _paragraph_to_markdown_line / _calculate_quality_score

Bugs reproduced:
  Bug 1: code blocks not detected — paragraphs in Code/Preformatted styles or monospace fonts come out as plain text
  Bug 2: heading outline level not applied — Headings with custom style names are not converted to #
  Bug 3: whitespace lost between runs — simple concat of para.text merges into "ClassNameAttribute"
  Bug 4: emoji misjudged as broken characters — _BROKEN_CHAR_PATTERN does not include the emoji range
"""

from unittest.mock import MagicMock, PropertyMock
import pytest

from app.pipeline.stage1_document_parser_agent import (
    _paragraph_to_markdown_line,
    _calculate_quality_score,
)


# ---------------------------------------------------------------------------
# Helper: python-docx Paragraph mock
# ---------------------------------------------------------------------------

def _make_para(text: str, style_name: str = "Normal", runs=None, outline_level: int | None = None):
    """Return an object that mimics a python-docx Paragraph."""
    para = MagicMock()
    para.text = text

    style = MagicMock()
    style.name = style_name
    para.style = style

    # runs: [(run_text, font_name, is_bold)]
    mock_runs = []
    if runs:
        for run_text, font_name, is_bold in runs:
            run = MagicMock()
            run.text = run_text
            font = MagicMock()
            font.name = font_name
            font.bold = is_bold
            run.font = font
            mock_runs.append(run)
    para.runs = mock_runs

    # outline level: XML element mock
    pPr = MagicMock()
    if outline_level is not None:
        outlineLvl = MagicMock()
        outlineLvl.val = outline_level
        pPr.outlineLvl = outlineLvl
    else:
        pPr.outlineLvl = None
    para._element = MagicMock()
    para._element.pPr = pPr

    return para


# ---------------------------------------------------------------------------
# Bug 1: code block detection
# ---------------------------------------------------------------------------

class TestCodeBlockDetection:
    def test_code_style_wraps_in_fence(self):
        """A paragraph with the style name 'Code' must be wrapped in a code fence."""
        para = _make_para("print('hello')", style_name="Code")
        result = _paragraph_to_markdown_line(para)
        assert result is not None
        assert result.strip().startswith("```") or "```" in result, (
            f"no code fence: {result!r}"
        )

    def test_preformatted_style_wraps_in_fence(self):
        """A paragraph with the style name 'Preformatted Text' must also be wrapped in a code fence."""
        para = _make_para("SELECT * FROM users;", style_name="Preformatted Text")
        result = _paragraph_to_markdown_line(para)
        assert result is not None
        assert "```" in result, f"no code fence: {result!r}"

    def test_consolas_font_wraps_in_fence(self):
        """A paragraph using the Consolas font must be wrapped in a code fence."""
        para = _make_para(
            "XFrameOptionsMiddleware",
            runs=[("XFrameOptionsMiddleware", "Consolas", False)],
        )
        result = _paragraph_to_markdown_line(para)
        assert result is not None
        assert "```" in result, f"no code fence for a Consolas font paragraph: {result!r}"

    def test_courier_new_font_wraps_in_fence(self):
        """A paragraph using the Courier New font must be wrapped in a code fence."""
        para = _make_para(
            "def view(request):",
            runs=[("def view(request):", "Courier New", False)],
        )
        result = _paragraph_to_markdown_line(para)
        assert result is not None
        assert "```" in result, f"no code fence for a Courier New paragraph: {result!r}"

    def test_normal_style_no_fence(self):
        """An ordinary Normal-style paragraph is not wrapped in a code fence."""
        para = _make_para("일반 본문 텍스트입니다.", style_name="Normal")
        result = _paragraph_to_markdown_line(para)
        assert result is not None
        assert "```" not in result


# ---------------------------------------------------------------------------
# Bug 2: Heading outline level detection
# ---------------------------------------------------------------------------

class TestHeadingOutlineLevel:
    def test_standard_heading1_still_works(self):
        """The existing 'Heading 1' style is still converted to #."""
        para = _make_para("소개", style_name="Heading 1")
        result = _paragraph_to_markdown_line(para)
        assert result == "# 소개"

    def test_lowercase_heading_style(self):
        """The lowercase 'heading 1' style must also be converted to #."""
        para = _make_para("소개", style_name="heading 1")
        result = _paragraph_to_markdown_line(para)
        assert result is not None
        assert result.startswith("#"), f"lowercase heading not detected: {result!r}"

    def test_outline_level_0_becomes_h1(self):
        """A paragraph with outline level=0 (meaning Heading 1) must be converted to #."""
        para = _make_para("챕터 제목", style_name="CustomHeadingStyle", outline_level=0)
        result = _paragraph_to_markdown_line(para)
        assert result is not None
        assert result.startswith("# "), f"outline level=0 → h1 failed: {result!r}"

    def test_outline_level_1_becomes_h2(self):
        """A paragraph with outline level=1 (meaning Heading 2) must be converted to ##."""
        para = _make_para("섹션 제목", style_name="CustomStyle", outline_level=1)
        result = _paragraph_to_markdown_line(para)
        assert result is not None
        assert result.startswith("## "), f"outline level=1 → h2 failed: {result!r}"

    def test_outline_level_2_becomes_h3(self):
        """outline level=2 → must be converted to ###."""
        para = _make_para("소제목", style_name="AnotherStyle", outline_level=2)
        result = _paragraph_to_markdown_line(para)
        assert result is not None
        assert result.startswith("### "), f"outline level=2 → h3 failed: {result!r}"


# ---------------------------------------------------------------------------
# Bug 3: preserve whitespace between runs
# ---------------------------------------------------------------------------

class TestRunSpacePreservation:
    def test_runs_with_existing_spaces_preserved(self):
        """Original whitespace between runs is kept after merging."""
        para = _make_para(
            "XFrameOptionsMiddleware X-Frame-Options",
            runs=[
                ("XFrameOptionsMiddleware ", "Calibri", True),
                ("X-Frame-Options", "Calibri", False),
            ],
        )
        result = _paragraph_to_markdown_line(para)
        assert result is not None
        # The two tokens must not come out joined
        assert "XFrameOptionsMiddlewareX-Frame-Options" not in result, (
            f"whitespace between runs lost: {result!r}"
        )

    def test_bold_run_produces_no_gap(self):
        """The output must stay distinguishable even without a whitespace run after a bold run."""
        para = _make_para(
            "ClassNameAttribute",
            runs=[
                ("ClassName", "Calibri", True),
                ("Attribute", "Calibri", False),
            ],
        )
        result = _paragraph_to_markdown_line(para)
        # At minimum, all of the original text must be included
        assert result is not None
        assert "ClassName" in result
        assert "Attribute" in result


# ---------------------------------------------------------------------------
# Bug 4: emoji misjudged as broken characters
# ---------------------------------------------------------------------------

class TestEmojiNotBrokenChar:
    """_calculate_quality_score must not count emoji as broken characters."""

    EMOJI_HEAVY_MD = (
        "# Django Clickjacking 보안\n\n"
        "| 상태 | 설명 |\n"
        "| --- | --- |\n"
        "| 🟢 허용 | 공개 위젯 뷰 |\n"
        "| 🔴 차단 | 기본 미들웨어 적용 |\n"
        "| 🟡 경고 | 커스텀 헤더 필요 |\n"
        "| ⚠ 주의 | X-Frame-Options 설정 확인 |\n"
        "| 🖥 데스크톱 | 전체 지원 |\n"
        "| 📊 통계 | 클릭재킹 공격 비율 |\n"
        "| ★ 추천 | SAMEORIGIN 옵션 |\n\n"
        "이모지가 포함된 표는 정상 마크다운입니다.\n" * 10
    )

    def test_emoji_does_not_lower_broken_ratio(self):
        """broken_ratio of markdown containing emoji must be below 2%."""
        score = _calculate_quality_score(self.EMOJI_HEAVY_MD, "docx", has_tables=True)
        # Check that broken_ratio < 0.02 → +20 points is earned
        # With the heading + table + length bonuses, the total must be at least 60
        assert score >= 60, (
            f"quality score too low because of emoji: {score} (expected >= 60)"
        )

    def test_emoji_only_paragraph_not_broken(self):
        """A paragraph made only of emoji is not treated as broken characters either."""
        emoji_line = "🔴 🟡 🟢 ⚠ 🖥 📊 ★ 🔵"
        md = "# 제목\n\n" + emoji_line + "\n\n" + ("본문 내용입니다.\n" * 20)
        score = _calculate_quality_score(md, "docx")
        assert score >= 50, f"quality too low because of an emoji paragraph: {score}"

    def test_misc_symbols_not_broken(self):
        """The U+2600-U+27BF range (Misc Symbols/Dingbats such as ⚠ ★) is also handled correctly."""
        md = "# 제목\n\n⚠ 경고 메시지\n★ 별점 5개\n☑ 완료\n\n" + ("내용 " * 50)
        score = _calculate_quality_score(md, "docx")
        assert score >= 50, f"Misc Symbols treated as broken characters: {score}"

    def test_pure_ascii_korean_still_high_score(self):
        """An ordinary document without emoji still gets a high score."""
        md = "# 제목\n\n## 소제목\n\n본문 내용입니다. " * 30
        score = _calculate_quality_score(md, "docx")
        assert score >= 75, f"score of a normal document dropped (regression): {score}"


# ---------------------------------------------------------------------------
# Bug 5: filter empty rows in DOCX tables
# ---------------------------------------------------------------------------

from unittest.mock import patch, MagicMock as MM

from app.pipeline.stage1_document_parser_agent import _convert_docx_with_python_docx


def _make_docx_table(rows_data: list[list[str]]):
    """Return a python-docx Document + Table mock."""
    doc = MM()
    table = MM()

    mock_rows = []
    for row_data in rows_data:
        row = MM()
        cells = []
        for cell_text in row_data:
            cell = MM()
            cell.text = cell_text
            cell._tc = object()  # unique identity
            cells.append(cell)
        row.cells = cells
        mock_rows.append(row)

    table.rows = mock_rows

    # body element: contains only one table
    tbl_elem = MM()
    tbl_elem.tag = "tbl"

    doc.element = MM()
    doc.element.body = [tbl_elem]

    return doc, table, tbl_elem


class TestDocxTableEmptyRowFiltering:
    def test_all_empty_row_is_excluded(self):
        """Rows whose cells are all empty must be excluded from the Markdown table."""
        rows_data = [
            ["번호", "기법", "예시"],          # header
            ["1", "Query Parameterization", "cursor.execute(sql)"],
            ["2", "", ""],                    # empty row
            ["3", "Input Validation", "isdigit()"],
            ["", "", ""],                     # completely empty row
        ]
        from docx import Document
        import io, struct

        # Calling _convert_docx_with_python_docx directly is hard without real python-docx objects,
        # so extract and test the _build_table_markdown helper separately
        from app.pipeline.stage1_document_parser_agent import _table_rows_to_markdown
        result = _table_rows_to_markdown(rows_data)
        assert result is not None

        # Completely empty rows ("", "", "") must not be in the result
        lines = [l for l in result.split("\n") if l.strip()]
        empty_data_lines = [l for l in lines if l.strip("| ").replace("|", "").strip() == ""]
        assert len(empty_data_lines) == 0, (
            f"a completely empty row is included:\n{result}"
        )

    def test_partial_empty_row_is_kept(self):
        """Rows with only some empty cells must be kept."""
        rows_data = [
            ["번호", "기법", "예시"],
            ["2", "", "QuerySet API"],   # only the middle cell is empty
        ]
        from app.pipeline.stage1_document_parser_agent import _table_rows_to_markdown
        result = _table_rows_to_markdown(rows_data)
        assert result is not None
        assert "QuerySet API" in result, f"a partially empty row was removed: {result}"

    def test_header_row_never_excluded(self):
        """The header row (first row) is not excluded even if empty."""
        rows_data = [
            ["번호", "기법", "예시"],
            ["", "", ""],
        ]
        from app.pipeline.stage1_document_parser_agent import _table_rows_to_markdown
        result = _table_rows_to_markdown(rows_data)
        assert result is not None
        assert "번호" in result, f"the header row was removed: {result}"


# ---------------------------------------------------------------------------
# Bug 6: DOCX text box content not extracted
# ---------------------------------------------------------------------------

from app.pipeline.stage1_document_parser_agent import _extract_textbox_lines_from_para


def _make_txbx_para_elem(textbox_texts: list[str], anchor_text: str = ""):
    """Create a minimal w:p lxml element containing w:txbxContent.

    A real DOCX uses the path drawing > anchor > graphic > ... > wps:txbx > w:txbxContent,
    but iter() searches at any depth, so
    the simple structure w:p > w:txbxContent behaves the same.
    """
    from lxml import etree
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

    para = etree.Element(f"{{{W}}}p")

    if anchor_text:
        r = etree.SubElement(para, f"{{{W}}}r")
        t = etree.SubElement(r, f"{{{W}}}t")
        t.text = anchor_text

    txbx_content = etree.SubElement(para, f"{{{W}}}txbxContent")
    for text in textbox_texts:
        p = etree.SubElement(txbx_content, f"{{{W}}}p")
        r = etree.SubElement(p, f"{{{W}}}r")
        t_elem = etree.SubElement(r, f"{{{W}}}t")
        t_elem.text = text

    return para


class TestTextBoxExtraction:
    def test_single_textbox_text_extracted(self):
        """A single text inside a text box is extracted."""
        elem = _make_txbx_para_elem(["🛒 Django 공식 문서 예시"])
        result = _extract_textbox_lines_from_para(elem)
        assert "Django 공식 문서 예시" in " ".join(result), (
            f"text box content not extracted: {result}"
        )

    def test_multiline_textbox_all_lines_extracted(self):
        """If a text box has several paragraphs, all of them are extracted."""
        lines = [
            "온라인 쇼핑몰에 로그인된 사용자가",
            "'지금 구매' 버튼을 클릭할 수 있는 페이지가 있습니다.",
            "공격자는 자신의 사이트에 iframe을 올려서 버튼을 숨깁니다.",
        ]
        elem = _make_txbx_para_elem(lines)
        result = _extract_textbox_lines_from_para(elem)
        assert len(result) == 3, f"paragraph count mismatch: {result}"
        assert result[0] == lines[0]
        assert result[2] == lines[2]

    def test_no_textbox_returns_empty_list(self):
        """An ordinary paragraph without a text box returns an empty list."""
        from lxml import etree
        W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        para = etree.Element(f"{{{W}}}p")
        r = etree.SubElement(para, f"{{{W}}}r")
        t = etree.SubElement(r, f"{{{W}}}t")
        t.text = "일반 단락 텍스트"
        result = _extract_textbox_lines_from_para(para)
        assert result == [], f"false text box detection in a normal paragraph: {result}"

    def test_empty_textbox_lines_excluded(self):
        """Completely empty paragraphs inside a text box are excluded from the result."""
        elem = _make_txbx_para_elem(["내용 있음", "", "   "])
        result = _extract_textbox_lines_from_para(elem)
        assert len(result) == 1, f"an empty paragraph is included: {result}"
        assert result[0] == "내용 있음"

    def test_deeply_nested_textbox_extracted(self):
        """Extracted even when deeply nested as in a real DOCX: drawing > anchor > ..."""
        from lxml import etree
        W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"

        para = etree.Element(f"{{{W}}}p")
        r = etree.SubElement(para, f"{{{W}}}r")
        drawing = etree.SubElement(r, f"{{{W}}}drawing")
        anchor = etree.SubElement(drawing, f"{{{WP}}}anchor")
        # txbxContent after several layers under anchor
        txbx_content = etree.SubElement(anchor, f"{{{W}}}txbxContent")
        p = etree.SubElement(txbx_content, f"{{{W}}}p")
        r2 = etree.SubElement(p, f"{{{W}}}r")
        t = etree.SubElement(r2, f"{{{W}}}t")
        t.text = "중첩 텍스트 박스"

        result = _extract_textbox_lines_from_para(para)
        assert "중첩 텍스트 박스" in result, f"deeply nested text box not extracted: {result}"


# ---------------------------------------------------------------------------
# Bug 7: LibreOffice PDF fallback not implemented for low-quality DOCX
# ---------------------------------------------------------------------------

import subprocess
from unittest.mock import patch, MagicMock

from app.pipeline.stage1_document_parser_agent import _convert_docx_to_pdf_via_libreoffice


class TestLibreOfficePdfFallback:
    def test_sequence_has_libreoffice_pdf_first(self):
        """libreoffice_pdf must be the first parser in _DOCX_PARSER_SEQUENCE."""
        from app.pipeline.stage1_document_parser_agent import _DOCX_PARSER_SEQUENCE
        assert "libreoffice_pdf" in _DOCX_PARSER_SEQUENCE, "libreoffice_pdf is not in the sequence"
        assert _DOCX_PARSER_SEQUENCE[0] == "libreoffice_pdf", (
            f"libreoffice_pdf is not first: {_DOCX_PARSER_SEQUENCE}"
        )
        idx_lo = _DOCX_PARSER_SEQUENCE.index("libreoffice_pdf")
        idx_docx = _DOCX_PARSER_SEQUENCE.index("python_docx")
        idx_us = _DOCX_PARSER_SEQUENCE.index("unstructured")
        assert idx_lo < idx_docx < idx_us, (
            f"wrong order: libreoffice_pdf={idx_lo}, python_docx={idx_docx}, unstructured={idx_us}"
        )

    @patch("subprocess.run")
    def test_conversion_calls_libreoffice_with_correct_args(self, mock_run):
        """Calls LibreOffice with the --headless --convert-to pdf --outdir arguments."""
        mock_run.return_value = MagicMock(returncode=0, stderr=b"")
        # Mock as if the PDF file had actually been created
        with patch("os.path.exists", return_value=True):
            try:
                _convert_docx_to_pdf_via_libreoffice("/tmp/test.docx")
            except Exception:
                pass  # Ignore exceptions other than file existence
        mock_run.assert_called_once()
        cmd_args = mock_run.call_args[0][0]
        assert "libreoffice" in cmd_args[0], "libreoffice executable name missing"
        assert "--headless" in cmd_args, "--headless missing"
        assert "--convert-to" in cmd_args, "--convert-to missing"
        assert "pdf" in cmd_args, "pdf format not specified"
        assert "--outdir" in cmd_args, "--outdir missing"

    @patch("subprocess.run")
    def test_conversion_success_returns_pdf_path(self, mock_run):
        """Returns a path with the .pdf extension on success."""
        mock_run.return_value = MagicMock(returncode=0, stderr=b"")
        with patch("os.path.exists", return_value=True):
            result = _convert_docx_to_pdf_via_libreoffice("/tmp/myfile.docx")
        assert result.endswith(".pdf"), f"PDF path not returned: {result}"
        assert "myfile" in result, f"original file name not in the PDF path: {result}"

    @patch("subprocess.run")
    def test_conversion_nonzero_exit_raises_runtime_error(self, mock_run):
        """Raises RuntimeError when LibreOffice exits abnormally."""
        mock_run.return_value = MagicMock(returncode=1, stderr=b"conversion failed")
        with pytest.raises(RuntimeError, match="LibreOffice"):
            _convert_docx_to_pdf_via_libreoffice("/tmp/test.docx")

    @patch("subprocess.run")
    def test_conversion_timeout_raises_runtime_error(self, mock_run):
        """Raises RuntimeError when LibreOffice exceeds 60 seconds."""
        mock_run.side_effect = subprocess.TimeoutExpired(cmd=["libreoffice"], timeout=60)
        with pytest.raises(RuntimeError, match="타임아웃"):
            _convert_docx_to_pdf_via_libreoffice("/tmp/test.docx")
