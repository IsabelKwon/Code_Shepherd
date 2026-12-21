"""
Stage 1: Document Parser Agent (trc_0001)

Supported formats: PDF · DOCX · PPTX · TXT · MD
- TXT / MD: read directly
- DOCX / PPTX / PDF (mostly text): unstructured library
- PDF (complex images/tables): Gemini Multimodal fallback

Output:
    state["raw_markdown"]          converted Markdown string
    state["markdown_storage_path"] path of the saved Markdown file
    state["status"]                stays "processing" (validation happens in Stage 2)
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import httpx

if TYPE_CHECKING:
    from app.pipeline.models import DocPipelineState
    from app.storage import Storage

logger = logging.getLogger(__name__)

from langchain_core.messages import HumanMessage, SystemMessage

from app.pipeline._gemini import call_gemini_with_retry

# Use the Gemini Multimodal fallback when the image ratio in a PDF is at or above this value
GEMINI_FALLBACK_IMAGE_RATIO = float(os.getenv("GEMINI_FALLBACK_IMAGE_RATIO", "0.3"))


# ---------------------------------------------------------------------------
# Internal conversion logic
# ---------------------------------------------------------------------------

def _read_text_file(file_path: str) -> str:
    return Path(file_path).read_text(encoding="utf-8", errors="replace")


def _html_table_to_markdown(html: str) -> str:
    """Convert an HTML <table> string → Markdown pipe table.

    Parses with BeautifulSoup(lxml) and handles colspan/rowspan/multi-line cells.
    - colspan=N: pad as the content cell + (N-1) empty cells
    - rowspan=N: repeat the content in the N-1 rows below (prevents content loss)
    - Inline tags such as <br>: converted to spaces
    """
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "lxml")
    table = soup.find("table")
    if not table:
        return html

    rows = table.find_all("tr")
    if not rows:
        return html

    # rowspan_tracker[col] = (remaining rows, cell content)
    rowspan_tracker: dict[int, tuple[int, str]] = {}
    md_rows: list[str] = []

    for row_idx, row in enumerate(rows):
        cells = row.find_all(["td", "th"])
        row_data: list[str] = []
        cell_iter = iter(cells)
        col = 0

        while True:
            # If this column is occupied by a rowspan from a row above, repeat the content
            if col in rowspan_tracker and rowspan_tracker[col][0] > 0:
                remaining, content = rowspan_tracker[col]
                row_data.append(content)
                rowspan_tracker[col] = (remaining - 1, content)
                col += 1
                continue

            # Get the next actual cell
            cell = next(cell_iter, None)
            if cell is None:
                break

            # Cell text: <br>→space, strip other tags, collapse consecutive whitespace
            text = cell.get_text(separator=" ").strip()
            text = " ".join(text.split())

            colspan = int(cell.get("colspan", 1) or 1)
            rowspan = int(cell.get("rowspan", 1) or 1)

            row_data.append(text)

            # If this cell has rowspan > 1, track it for the rows below
            if rowspan > 1:
                rowspan_tracker[col] = (rowspan - 1, text)

            col += 1

            # colspan padding: add empty cells
            for _ in range(colspan - 1):
                row_data.append("")
                col += 1

        # Fill rowspan slots remaining at the end of the row
        while col in rowspan_tracker and rowspan_tracker[col][0] > 0:
            remaining, content = rowspan_tracker[col]
            row_data.append(content)
            rowspan_tracker[col] = (remaining - 1, content)
            col += 1

        if not row_data:
            continue

        md_rows.append("| " + " | ".join(row_data) + " |")
        if row_idx == 0:
            md_rows.append("| " + " | ".join(["---"] * len(row_data)) + " |")

    return "\n".join(md_rows) if md_rows else html


def _elements_to_markdown(elements: list) -> str:
    """Convert a list of unstructured Elements → Markdown string."""
    lines: list[str] = []
    for el in elements:
        el_type = type(el).__name__
        text = el.text.strip() if el.text else ""
        if not text:
            continue

        if el_type == "Title":
            # category_depth: 0 → ##, 1 → ###, 2+ → #### (max ####)
            depth = getattr(el.metadata, "category_depth", None) or 0
            level = min(int(depth) + 2, 4)
            lines.append(f"{'#' * level} {text}")
        elif el_type in ("NarrativeText", "Text"):
            lines.append(text)
        elif el_type == "ListItem":
            lines.append(f"- {text}")
        elif el_type == "Table":
            html = getattr(el.metadata, "text_as_html", None)
            if html:
                lines.append(_html_table_to_markdown(html))
            else:
                lines.append(text)
        elif el_type == "Image":
            lines.append(f"<!-- Image: {text} -->")
        elif el_type == "Header":
            lines.append(f"### {text}")
        elif el_type == "Footer":
            pass  # Exclude footers
        else:
            lines.append(text)

    return "\n\n".join(lines)


_CODE_FONTS = frozenset({
    "Courier New", "Courier", "Consolas", "Monaco",
    "Lucida Console", "Source Code Pro", "DejaVu Sans Mono",
})


def _para_text_from_runs(para) -> str:
    """Reassemble text run by run. Falls back to para.text if there are no runs."""
    runs = getattr(para, "runs", None)
    if runs:
        return "".join(r.text for r in runs if r.text)
    return para.text or ""


def _get_outline_level(para) -> int | None:
    """Return the outlineLvl value from the paragraph XML, or None if absent."""
    try:
        pPr = para._element.pPr
        if pPr is not None and pPr.outlineLvl is not None:
            return int(pPr.outlineLvl.val)
    except Exception:
        pass
    return None


def _is_code_paragraph(para, style_name: str) -> bool:
    """Determine whether the paragraph should be treated as a code block."""
    style_lower = style_name.lower()
    if "code" in style_lower or "preformat" in style_lower:
        return True
    runs = getattr(para, "runs", None)
    if runs:
        for run in runs:
            font_name = getattr(getattr(run, "font", None), "name", None) or ""
            if font_name in _CODE_FONTS:
                return True
    return False


def _paragraph_to_markdown_line(para) -> str | None:
    """python-docx Paragraph → Markdown line. Returns None for empty paragraphs."""
    text = _para_text_from_runs(para).strip()
    if not text:
        return None

    style_name: str = (para.style.name if para.style else "") or ""

    # Bug 1 fix: detect code blocks (style name "Code"/"Preformatted" or monospace font)
    if _is_code_paragraph(para, style_name):
        return f"```\n{text}\n```"

    # Bug 2 fix: detect headings — case-insensitive style name + XML outline level fallback
    style_lower = style_name.lower()
    heading_level: int | None = None

    if style_lower.startswith(("heading", "제목")):
        tokens = style_name.split()
        try:
            heading_level = min(int(tokens[-1]), 4)
        except (ValueError, IndexError):
            pass

    if heading_level is None:
        outline = _get_outline_level(para)
        if outline is not None:
            heading_level = min(outline + 1, 4)

    if heading_level is not None:
        return f"{'#' * heading_level} {text}"

    if style_name in ("Title", "제목"):
        return f"# {text}"

    if "List" in style_name:
        return f"- {text}"

    return text


def _table_rows_to_markdown(rows_data: list[list[str]]) -> str:
    """2D array of cell text → Markdown pipe table string.

    - The header row (index 0) is always included
    - Later rows whose cells are all empty are excluded (avoids empty-row noise from image cells)
    """
    if not rows_data:
        return ""
    md_lines: list[str] = []
    for i, row in enumerate(rows_data):
        is_header = i == 0
        all_empty = all(cell.strip() == "" for cell in row)
        if not is_header and all_empty:
            continue  # Exclude completely empty data rows
        md_lines.append("| " + " | ".join(row) + " |")
        if is_header:
            md_lines.append("| " + " | ".join(["---"] * len(row)) + " |")
    return "\n".join(md_lines)


def _convert_docx_to_pdf_via_libreoffice(file_path: str) -> str:
    """Convert DOCX to PDF with headless LibreOffice.

    The returned PDF is saved in a temporary directory.
    Clean up after use with shutil.rmtree(os.path.dirname(pdf_path)).

    Raises:
        RuntimeError: on conversion failure, missing output file, or timeout
    """
    import shutil
    import subprocess
    import tempfile

    tmp_dir = tempfile.mkdtemp(prefix="lo_docx2pdf_")
    try:
        result = subprocess.run(
            ["libreoffice", "--headless", "--convert-to", "pdf", "--outdir", tmp_dir, file_path],
            capture_output=True,
            timeout=60,
        )
        if result.returncode != 0:
            raise RuntimeError(
                f"LibreOffice conversion failed (exit={result.returncode}): "
                f"{result.stderr.decode(errors='replace')}"
            )
        base_name = os.path.splitext(os.path.basename(file_path))[0]
        pdf_path = os.path.join(tmp_dir, f"{base_name}.pdf")
        if not os.path.exists(pdf_path):
            raise RuntimeError(f"LibreOffice conversion finished but there is no PDF file: {pdf_path}")
        return pdf_path
    except subprocess.TimeoutExpired:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise RuntimeError("LibreOffice 변환 타임아웃 (60초 초과)")
    except RuntimeError:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    except Exception as e:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise RuntimeError(f"Exception during LibreOffice conversion: {e}") from e


def _extract_textbox_lines_from_para(para_elem) -> list[str]:
    """Extract text lines from w:txbxContent nested inside a w:p element.

    Text boxes are attached to an anchor paragraph (`<w:p>`), so inserting
    the extracted content right after that paragraph preserves document order.

    Actual DOCX structure:
      w:p > w:r > w:drawing > wp:anchor > a:graphic > ... > wps:txbx > w:txbxContent
    iter() searches at any depth, so this works regardless of the intermediate path.
    """
    from docx.oxml.ns import qn as _qn
    lines: list[str] = []
    for txbx_content in para_elem.iter(_qn("w:txbxContent")):
        for p_elem in txbx_content.findall(_qn("w:p")):
            text = "".join(t.text for t in p_elem.iter(_qn("w:t")) if t.text)
            if text.strip():
                lines.append(text.strip())
    return lines


def _convert_docx_with_python_docx(file_path: str) -> str:
    """Convert DOCX to Markdown with python-docx. Processes paragraphs, text boxes and tables in document order."""
    from docx import Document
    from docx.text.paragraph import Paragraph as DocxParagraph
    from docx.table import Table as DocxTable

    doc = Document(file_path)
    blocks: list[str] = []

    for child in doc.element.body:
        tag = child.tag.split("}")[-1] if "}" in child.tag else child.tag

        if tag == "p":
            para = DocxParagraph(child, doc)
            line = _paragraph_to_markdown_line(para)
            if line:
                blocks.append(line)
            # Text boxes: insert right after the anchor paragraph → preserves document order
            for tb_line in _extract_textbox_lines_from_para(child):
                blocks.append(tb_line)

        elif tag == "tbl":
            table = DocxTable(child, doc)
            rows_data: list[list[str]] = []
            for row in table.rows:
                # row.cells returns merged cells more than once (deduplicate by _tc)
                seen: set[int] = set()
                unique_cells: list[str] = []
                for cell in row.cells:
                    tc_id = id(cell._tc)
                    if tc_id not in seen:
                        seen.add(tc_id)
                        unique_cells.append(cell.text.strip().replace("\n", " "))
                rows_data.append(unique_cells)
            tbl_md = _table_rows_to_markdown(rows_data)
            if tbl_md:
                blocks.append(tbl_md)

    return "\n\n".join(blocks)


def _convert_with_unstructured(file_path: str, file_type: str) -> tuple[str, float]:
    """
    Convert a document with the unstructured library.
    Returns: (markdown string, ratio of image elements)

    Strategy selection criteria:
    - "fast" (default): based on pdfminer, no model download, finishes within 5 seconds.
      When the image/table ratio is high, the Gemini Multimodal fallback takes over automatically.
    - "hi_res": based on YOLO layout + OCR. Requires a HuggingFace model download (~tens of seconds);
      complex PDFs exceed the 90-second harness timeout → set AGENT_TIMEOUT_SECONDS to 300 or more
      and use only in production.
    """
    from unstructured.partition.auto import partition

    _strategy = os.getenv("UNSTRUCTURED_STRATEGY", "fast")
    try:
        elements = partition(
            filename=file_path,
            strategy=_strategy,
            infer_table_structure=True,
        )
    except ImportError:
        elements = partition(filename=file_path)
    total = len(elements)
    image_count = sum(1 for el in elements if type(el).__name__ == "Image")
    image_ratio = image_count / total if total > 0 else 0.0

    markdown = _elements_to_markdown(elements)
    return markdown, image_ratio


def _convert_pdf_with_pymupdf(file_path: str) -> tuple[str, float]:
    """
    Convert PDF to Markdown with PyMuPDF (fitz).
    Returns: (markdown string, ratio of image elements)

    Pros: no model download, C++ based, finishes within 1-3 seconds.
    Limits: cannot extract text inside images (scans) → falls back to Gemini when image_ratio is high.
    """
    try:
        import fitz  # PyMuPDF
    except ImportError:
        logger.warning("PyMuPDF not installed — falling back to unstructured. pip install pymupdf")
        return _convert_with_unstructured(file_path, "pdf")

    doc = fitz.open(file_path)
    blocks_md: list[str] = []
    total_blocks = 0
    image_blocks = 0

    for page in doc:
        # find_tables() — PyMuPDF 1.22+ recognizes table structure; convert to Markdown pipe tables
        try:
            page_tables = page.find_tables()
        except AttributeError:
            page_tables = []  # Fallback for older versions

        # Table bbox → Markdown conversion map
        table_md_by_bbox: dict[tuple, str] = {}
        for tbl in page_tables:
            rows = tbl.extract()
            if not rows:
                continue
            md_lines: list[str] = []
            for row_idx, row in enumerate(rows):
                cells = [str(cell or "").replace("\n", " ").strip() for cell in row]
                md_lines.append("| " + " | ".join(cells) + " |")
                if row_idx == 0:
                    md_lines.append("| " + " | ".join(["---"] * len(cells)) + " |")
            table_md_by_bbox[tuple(tbl.bbox)] = "\n".join(md_lines)

        emitted_tables: set[tuple] = set()

        blocks = page.get_text("dict", flags=fitz.TEXT_PRESERVE_WHITESPACE)["blocks"]
        for block in blocks:
            total_blocks += 1
            btype = block.get("type", 0)
            if btype == 1:  # Image block
                image_blocks += 1
                blocks_md.append("<!-- Image -->\n")
                continue

            # Replace with the table Markdown when a text block overlaps the table area
            block_rect = fitz.Rect(block["bbox"])
            table_hit = False
            for tbbox, tmd in table_md_by_bbox.items():
                if block_rect.intersects(fitz.Rect(tbbox)):
                    table_hit = True
                    if tbbox not in emitted_tables:
                        emitted_tables.add(tbbox)
                        blocks_md.append(tmd)
                    break
            if table_hit:
                continue

            # Regular text block
            lines: list[str] = []
            for line in block.get("lines", []):
                line_text = "".join(span["text"] for span in line.get("spans", []))
                line_text = line_text.strip()
                if line_text:
                    lines.append(line_text)
            if not lines:
                continue
            text = " ".join(lines)

            # Estimate headings from font size
            sizes = [span["size"] for line in block.get("lines", []) for span in line.get("spans", [])]
            avg_size = sum(sizes) / len(sizes) if sizes else 12
            if avg_size >= 18:
                blocks_md.append(f"# {text}")
            elif avg_size >= 15:
                blocks_md.append(f"## {text}")
            elif avg_size >= 13:
                blocks_md.append(f"### {text}")
            else:
                blocks_md.append(text)

    doc.close()

    image_ratio = image_blocks / total_blocks if total_blocks > 0 else 0.0
    markdown = "\n\n".join(b for b in blocks_md if b.strip())
    return markdown, image_ratio


async def _convert_pdf_with_gemini(file_path: str) -> str:
    """
    Convert PDF to Markdown with Gemini Multimodal.
    Fallback strategy for PDFs with many images/tables.
    """
    with open(file_path, "rb") as f:
        pdf_bytes = f.read()

    encoded = base64.b64encode(pdf_bytes).decode()

    prompt = (
        "이 PDF 문서를 Markdown 형식으로 변환해주세요.\n"
        "규칙:\n"
        "- 주요 제목은 ##, 소제목은 ###\n"
        "- 표는 Markdown 표(| 형식) 유지\n"
        "- 이미지는 <!-- Image description --> 형태로 설명 포함\n"
        "- 페이지 번호, 머리글/바닥글은 제외\n"
        "원본 구조를 최대한 보존하세요."
    )

    message = HumanMessage(
        content=[
            {"type": "text", "text": prompt},
            {
                "type": "image_url",
                "image_url": {"url": f"data:application/pdf;base64,{encoded}"},
            },
        ]
    )

    response = await call_gemini_with_retry([message])
    return response.content


# ---------------------------------------------------------------------------
# Document Parser Agent — new functions in Sprint 1
# ---------------------------------------------------------------------------

def _diagnose_pdf(file_path: str) -> dict:
    """Quickly scan PDF complexity with PyMuPDF."""
    try:
        import fitz
    except ImportError:
        return {"complexity": "LOW", "has_tables": False, "has_images": False,
                "page_count": None, "image_ratio": 0.0}
    try:
        doc = fitz.open(file_path)
    except Exception:
        return {"complexity": "LOW", "has_tables": False, "has_images": False,
                "page_count": None, "image_ratio": 0.0}

    page_count = len(doc)
    total_blocks = 0
    image_blocks = 0
    table_page_count = 0
    # Sample at most 10 pages for table detection (keeps it fast)
    sample_limit = min(10, page_count)
    for i, page in enumerate(doc):
        blocks = page.get_text("dict", flags=0)["blocks"]
        for block in blocks:
            total_blocks += 1
            if block.get("type", 0) == 1:
                image_blocks += 1
        if i < sample_limit:
            try:
                if page.find_tables().tables:
                    table_page_count += 1
            except Exception:
                pass
    doc.close()
    # Extrapolate the sampled table ratio to all pages
    if sample_limit < page_count and sample_limit > 0:
        table_page_count = int(table_page_count * page_count / sample_limit)

    has_tables = table_page_count > 0
    image_ratio = image_blocks / total_blocks if total_blocks > 0 else 0.0
    table_ratio = table_page_count / page_count if page_count > 0 else 0.0

    # A PDF with even one detected table is structured content → suited to Upstage
    if image_ratio >= 0.5 or has_tables:
        complexity = "HIGH"
    elif image_ratio >= 0.3 or table_ratio >= 0.1:
        complexity = "MEDIUM"
    else:
        complexity = "LOW"

    return {
        "complexity": complexity,
        "has_tables": has_tables,
        "has_images": image_blocks > 0,
        "page_count": page_count,
        "image_ratio": image_ratio,
    }


def _diagnose_docx(file_path: str) -> dict:
    """Quickly scan DOCX with python-docx."""
    try:
        from docx import Document
        doc = Document(file_path)
        return {
            "complexity": "LOW",
            "has_tables": len(doc.tables) > 0,
            "has_images": False,
            "page_count": None,
            "image_ratio": 0.0,
        }
    except Exception:
        return {"complexity": "LOW", "has_tables": False, "has_images": False,
                "page_count": None, "image_ratio": 0.0}


def _diagnose_document(file_path: str, file_type: str) -> dict:
    """
    Quickly diagnose document complexity (the caller applies a 3-second timeout).

    Returns dict with keys:
        complexity: "LOW" | "MEDIUM" | "HIGH"
        has_tables: bool
        has_images: bool
        page_count: int | None
        image_ratio: float
    """
    if file_type in ("txt", "md", "pptx"):
        return {"complexity": "LOW", "has_tables": False, "has_images": False,
                "page_count": None, "image_ratio": 0.0}
    if file_type == "docx":
        return _diagnose_docx(file_path)
    if file_type == "pdf":
        return _diagnose_pdf(file_path)
    return {"complexity": "LOW", "has_tables": False, "has_images": False,
            "page_count": None, "image_ratio": 0.0}


# ---------------------------------------------------------------------------
# Upstage Document AI — daily call counter (process memory, reset by date)
# ---------------------------------------------------------------------------

_upstage_daily_counter: dict = {"date": None, "count": 0}


def _check_upstage_daily_limit() -> bool:
    """Check whether today's Upstage call count is below UPSTAGE_DAILY_LIMIT.

    Returning True increments the counter by 1. Returning False leaves it unchanged.
    Resets the counter when the date changes.
    """
    today = str(date.today())
    limit = int(os.getenv("UPSTAGE_DAILY_LIMIT", "100"))

    if _upstage_daily_counter["date"] != today:
        _upstage_daily_counter["date"] = today
        _upstage_daily_counter["count"] = 0

    if _upstage_daily_counter["count"] >= limit:
        return False

    _upstage_daily_counter["count"] += 1
    return True


async def _convert_with_upstage(file_path: str) -> str:
    """Convert PDF to Markdown with Upstage Document AI.

    Only for HIGH complexity PDFs (scans, official documents, table-dense documents).
    Requires the UPSTAGE_API_KEY environment variable.
    Over 100 pages, converts in parts and joins the results.
    """
    api_key = os.getenv("UPSTAGE_API_KEY", "")
    upstage_page_limit = 100

    try:
        import fitz as _fitz
        doc = _fitz.open(file_path)
        total_pages = len(doc)
        doc.close()
    except Exception:
        total_pages = 0

    if total_pages <= upstage_page_limit:
        return await _upstage_single_call(file_path, api_key)

    # Convert in 100-page parts, then join
    import tempfile
    parts: list[str] = []
    try:
        import fitz as _fitz
        src_doc = _fitz.open(file_path)
        for start in range(0, total_pages, upstage_page_limit):
            end = min(start + upstage_page_limit, total_pages)
            chunk_doc = _fitz.open()
            chunk_doc.insert_pdf(src_doc, from_page=start, to_page=end - 1)
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
                chunk_doc.save(tmp.name)
                chunk_path = tmp.name
            chunk_doc.close()
            part_md = await _upstage_single_call(chunk_path, api_key)
            Path(chunk_path).unlink(missing_ok=True)
            if part_md:
                parts.append(part_md)
        src_doc.close()
    except Exception as exc:
        logger.error(f"Upstage split conversion failed: {exc}")
    return "\n\n".join(parts)


def _normalize_korean_lists(markdown: str) -> str:
    """Convert Korean list patterns to '- ' bullets.

    Patterns handled (only at the start of a line):
    - 가. 나. 다. ... 하. (Hangul letters 가-하 + period)
    - (가) (나) (다) ... (하) parenthesized pattern
    - ① ~ ⑳  circled numbers
    - 1) 2) 3) ... number + closing parenthesis
    """
    # Range ① ~ ⑳ (U+2460 ~ U+2473)
    circled_numbers = "".join(chr(0x2460 + i) for i in range(20))

    lines = markdown.split("\n")
    result_lines: list[str] = []
    for line in lines:
        # 가. ~ 하. (Hangul order: 가나다라마바사아자차카타파하)
        if re.match(r"^[가나다라마바사아자차카타파하]\.\s", line):
            line = "- " + line[3:]
        # (가) ~ (하) parenthesized pattern
        elif re.match(r"^\([가나다라마바사아자차카타파하]\)\s", line):
            line = "- " + line[4:]
        # ① ~ ⑳
        elif line and line[0] in circled_numbers:
            line = "- " + line[1:].lstrip()
        # 1) 2) 3) ...
        elif re.match(r"^\d+\)\s", line):
            line = re.sub(r"^\d+\)\s+", "- ", line)
        result_lines.append(line)

    return "\n".join(result_lines)


def _normalize_heading_hierarchy(markdown: str) -> str:
    """Normalize heading levels. Shifts the minimum heading level to h1 (#).

    When Upstage returns every heading as # h1, the minimum is already 1, so nothing changes.
    Conversely, if the minimum level is ## (2) or deeper, subtract the offset so the minimum becomes h1.
    Example: ## h2, ### h3 → # h1, ## h2
    """
    lines = markdown.split("\n")
    heading_levels: list[int] = []
    for line in lines:
        m = re.match(r"^(#{1,6})\s", line)
        if m:
            heading_levels.append(len(m.group(1)))

    if not heading_levels:
        return markdown

    min_level = min(heading_levels)
    if min_level == 1:
        return markdown  # h1 is already the minimum level

    offset = min_level - 1
    result_lines: list[str] = []
    for line in lines:
        m = re.match(r"^(#{1,6})(\s.+)", line)
        if m:
            new_level = max(1, len(m.group(1)) - offset)
            result_lines.append("#" * new_level + m.group(2))
        else:
            result_lines.append(line)

    return "\n".join(result_lines)


def _strip_html_artifacts(markdown: str) -> str:
    """Remove non-table HTML remnants from the Upstage output.

    Processing order:
    1. Remove whole <figure>...</figure> blocks (image containers)
    2. Remove <img ...> tags (standalone images)
    3. <br> / <br/> / <br /> → convert to newlines
    4. Remove standard inline/block tags (<span>, <em>, <strong>, <p>, <div>) — content is kept
    5. Remove Upstage-specific figure/table reference tags (<그림 N-N>, <표 N-N>, <목록 N> etc.)
    6. Decode HTML entities (&nbsp;, &amp;, &lt;, &gt;, &quot;)

    <table> is left alone — table conversion is handled in a separate step.
    """
    import html

    # 1. Remove whole <figure>...</figure> blocks
    markdown = re.sub(r"<figure[^>]*>.*?</figure>", "", markdown, flags=re.DOTALL | re.IGNORECASE)

    # 2. Remove standalone <img ...> tags
    markdown = re.sub(r"<img\b[^>]*/?>", "", markdown, flags=re.IGNORECASE)

    # 3. Convert <br> → newline
    markdown = re.sub(r"<br\s*/?>", "\n", markdown, flags=re.IGNORECASE)

    # 4. Remove standard inline/block tags — content is kept (except <table/tr/td/th)
    markdown = re.sub(
        r"</?(?:span|em|strong|b|i|u|p|div|section|article|header|footer|aside|nav|main)[^>]*>",
        "",
        markdown,
        flags=re.IGNORECASE,
    )

    # 5. Remove Upstage-specific reference tags: <그림 N-N>, <표 N-N>, <목록 N> etc.
    # Tag patterns containing Hangul — standard HTML has no Hangul tags, so they are safe to remove
    markdown = re.sub(r"</?[가-힣][가-힣\w\s\-]*>", "", markdown)

    # 6. Decode HTML entities (&nbsp; → space, &amp; → &, etc.)
    markdown = markdown.replace("&nbsp;", " ")
    markdown = html.unescape(markdown)

    return markdown


def _normalize_heading_korean_list(markdown: str) -> str:
    """Convert Korean list patterns wrongly marked as headings into bullets.

    When Upstage returns list patterns such as (1), (가), 가., ① as H1~H3,
    convert them to `- ` bullets to remove the "wrong heading hierarchy" error from Gemini's quality evaluation.

    Converted (when a list pattern follows the heading prefix):
    - `# (N) text`  — parenthesized number
    - `# (가) text` — parenthesized Hangul
    - `# 가. text`  — Hangul letter + period
    - `# ① text`   — circled number

    Kept (not converted):
    - `# 1. Section name`   — number+period section number (a real section heading)
    - `# Heading text` — ordinary heading
    """
    circled_numbers = "".join(chr(0x2460 + i) for i in range(20))

    lines = markdown.split("\n")
    result: list[str] = []
    for line in lines:
        m = re.match(r"^(#{1,6})\s+(.*)", line)
        if not m:
            result.append(line)
            continue

        heading_text = m.group(2)

        # (N) parenthesized number or (가) parenthesized Hangul pattern
        if re.match(r"^\(\d+\)\s", heading_text) or re.match(
            r"^\([가나다라마바사아자차카타파하]\)\s", heading_text
        ):
            result.append("- " + heading_text)
            continue

        # 가. 나. 다. Hangul letter + period pattern
        if re.match(r"^[가나다라마바사아자차카타파하]\.\s", heading_text):
            result.append("- " + heading_text[3:])
            continue

        # ① ~ ⑳ circled number pattern
        if heading_text and heading_text[0] in circled_numbers:
            result.append("- " + heading_text[1:].lstrip())
            continue

        result.append(line)

    return "\n".join(result)


def _post_process_upstage_markdown(markdown: str) -> str:
    """Post-processing pipeline for Upstage responses.

    1. Normalize heading hierarchy (_normalize_heading_hierarchy)
    2. Convert Korean list patterns (_normalize_korean_lists)
    3. Convert Korean list patterns wrongly marked as headings (_normalize_heading_korean_list)
    4. Convert HTML tables → Markdown pipe tables (_html_table_to_markdown)
    5. Remove non-table HTML remnants (_strip_html_artifacts)
    """
    markdown = _normalize_heading_hierarchy(markdown)
    markdown = _normalize_korean_lists(markdown)
    markdown = _normalize_heading_korean_list(markdown)

    if "<table" in markdown:
        def _replace(match: re.Match) -> str:  # type: ignore[type-arg]
            converted = _html_table_to_markdown(match.group(0))
            # If conversion fails (original HTML returned as-is), replace with a comment
            if "<table" in converted:
                return "<!-- 표 변환 실패 — 원본 참조 필요 -->"
            return converted

        markdown = re.sub(r"<table[^>]*>.*?</table>", _replace, markdown, flags=re.DOTALL | re.IGNORECASE)

    markdown = _strip_html_artifacts(markdown)

    return markdown


async def _upstage_single_call(file_path: str, api_key: str) -> str:
    """Convert a single file with the Upstage Document Digitization API."""
    import json as _json
    with open(file_path, "rb") as f:
        pdf_bytes = f.read()

    async with httpx.AsyncClient(timeout=120.0) as client:
        response = await client.post(
            "https://api.upstage.ai/v1/document-digitization",
            headers={"Authorization": f"Bearer {api_key}"},
            files={
                "document": (os.path.basename(file_path), pdf_bytes, "application/pdf")
            },
            data={"model": "document-parse", "output_formats": _json.dumps(["markdown"])},
        )
        response.raise_for_status()
        content = response.json().get("content", {})
        if isinstance(content, dict):
            raw = content.get("markdown", "") or content.get("html", "") or content.get("text", "")
        else:
            raw = str(content) if content else ""

    # Convert to Markdown when Upstage returns an HTML table
    return _post_process_upstage_markdown(raw)


PARSER_QUALITY_THRESHOLD = int(os.getenv("PARSER_QUALITY_THRESHOLD", "60"))

# PDF parser attempt order (switches automatically when quality is low)
_PDF_PARSER_SEQUENCE = ["pymupdf", "unstructured", "gemini_ocr"]

# DOCX parser attempt order: LibreOffice PDF rendering first → python_docx → unstructured fallback
# LibreOffice fully renders tables/images/text boxes to PDF, so it is best for complex DOCX.
_DOCX_PARSER_SEQUENCE = ["libreoffice_pdf", "python_docx", "unstructured"]


async def _parse_with_quality_loop(
    file_path: str,
    file_type: str,
) -> tuple[str, str, int]:
    """
    Quality-based autonomous parser switching loop (core of the Stage 1 Agent).

    PDF: pymupdf → unstructured → gemini_ocr
    DOCX: python_docx → unstructured

    Observes each result with _calculate_quality_score() and
    returns immediately once PARSER_QUALITY_THRESHOLD is reached.
    If all fail, returns ("", "hitl_required", 0).

    Returns:
        (markdown, parser_used, quality_score)
    """
    threshold = int(os.getenv("PARSER_QUALITY_THRESHOLD", str(PARSER_QUALITY_THRESHOLD)))
    best_md, best_parser, best_score = "", "hitl_required", 0

    sequence = _DOCX_PARSER_SEQUENCE if file_type == "docx" else _PDF_PARSER_SEQUENCE
    for parser_name in sequence:
        # gemini_ocr is attempted only with an API key
        if parser_name == "gemini_ocr" and not os.getenv("GOOGLE_API_KEY", ""):
            logger.info("GOOGLE_API_KEY missing — skipping gemini_ocr")
            break

        try:
            if parser_name == "pymupdf":
                md, _ = await asyncio.to_thread(_convert_pdf_with_pymupdf, file_path)
            elif parser_name == "python_docx":
                md = await asyncio.to_thread(_convert_docx_with_python_docx, file_path)
            elif parser_name == "libreoffice_pdf":
                import shutil as _shutil
                pdf_path = await asyncio.to_thread(_convert_docx_to_pdf_via_libreoffice, file_path)
                try:
                    md, _ = await asyncio.to_thread(_convert_pdf_with_pymupdf, pdf_path)
                finally:
                    _shutil.rmtree(os.path.dirname(pdf_path), ignore_errors=True)
            elif parser_name == "unstructured":
                md, _ = await asyncio.to_thread(_convert_with_unstructured, file_path, file_type)
            else:  # gemini_ocr
                md = await _convert_pdf_with_gemini(file_path)
        except Exception as e:
            logger.warning(
                f"_parse_with_quality_loop: {parser_name} failed ({e}) → trying the next parser",
                extra={"file_path": file_path},
            )
            continue

        score = _calculate_quality_score(md, file_type)
        logger.info(
            f"_parse_with_quality_loop: {parser_name} quality={score}",
            extra={"file_path": file_path},
        )

        if score > best_score:
            best_md, best_parser, best_score = md, parser_name, score

        if score >= threshold:
            logger.info(f"_parse_with_quality_loop: {parser_name} reached the target (score={score})")
            return md, parser_name, score

    if best_score > 0 and best_parser != "hitl_required":
        logger.warning(
            f"_parse_with_quality_loop: every parser is below threshold({threshold}) — sent to HITL",
            extra={"best_parser": best_parser, "best_score": best_score},
        )

    return "", "hitl_required", 0


def _select_parser(file_type: str, complexity: str) -> str:
    """
    Select the best parser for the file type and complexity.

    Returns:
        "direct_read" | "python_docx" | "unstructured" | "pymupdf"
        | "upstage" | "hitl_required"

    Raises:
        ValueError: unsupported file format
    """
    if file_type in ("txt", "md"):
        return "direct_read"
    if file_type == "docx":
        return "python_docx"
    if file_type == "pptx":
        return "unstructured"
    if file_type == "pdf":
        if complexity == "HIGH":
            api_key = os.getenv("UPSTAGE_API_KEY", "")
            if api_key and api_key != "up_xxxx":
                return "upstage"
            return "hitl_required"
        return "pymupdf"
    raise ValueError(f"Unsupported file type: {file_type}")


_BROKEN_CHAR_PATTERN = re.compile(
    r"[^\x09\x0A\x0D\x20-\x7E가-힣぀-ヿ一-鿿À-ÿ]"
)


def _calculate_quality_score(
    markdown: str,
    file_type: str,
    has_tables: bool = False,
    has_images: bool = False,
    file_size_bytes: int = 0,
) -> int:
    """
    Compute a rule-based Markdown quality score (0~100, additive scoring).

    Scoring criteria:
        +30  length >= 200 characters
        +10  length >= 500 characters (bonus)
        +20  broken character ratio < 2%
        + 5  broken character ratio < 1% (bonus)
        +15  headings present (#~####, except PPTX)
        +15  tables preserved (has_tables=False OR '|' in markdown)
        + 5  image references (has_images=False OR '<!-- Image' in markdown)
    """
    length = len(markdown)
    if length == 0:
        return 0

    score = 0

    if length >= 200:
        score += 30
    if length >= 500:
        score += 10

    broken = _BROKEN_CHAR_PATTERN.findall(markdown)
    broken_ratio = len(broken) / max(length, 1)
    if broken_ratio < 0.02:
        score += 20
    if broken_ratio < 0.01:
        score += 5

    if file_type != "pptx":
        if re.search(r"^#{1,4} ", markdown, re.MULTILINE):
            score += 15
    else:
        score += 15  # No penalty for PPTX without headings

    if not has_tables or "|" in markdown:
        score += 15

    if not has_images or "<!-- Image" in markdown:
        score += 5

    return min(score, 100)


_FORMAT_CORRECT_SYSTEM = (
    "당신은 Markdown 문서 서식 교정 전문가입니다. "
    "문서의 내용(텍스트)은 절대 변경하지 말고, "
    "헤딩 계층 표 형식 리스트 구조 등 서식만 교정하세요. "
    "교정된 Markdown만 반환하고, 설명이나 주석은 포함하지 마세요."
)


async def _gemini_format_correct(markdown: str) -> str:
    """
    Correct the formatting of Markdown scoring 60~79 with Gemini.
    Returns the original markdown on failure or in a Mock LLM environment.
    """
    if os.getenv("USE_MOCK_LLM", "true").lower() == "true":
        return markdown

    prompt = f"다음 Markdown 문서의 서식을 교정해 주세요:\n\n{markdown}"
    try:
        response = await call_gemini_with_retry([
            SystemMessage(content=_FORMAT_CORRECT_SYSTEM),
            HumanMessage(content=prompt),
        ])
        return response.content
    except Exception as e:
        logger.warning(f"Gemini format correction failed, using the original: {e}")
        return markdown


def _make_hitl_result(
    parser_name: str,
    complexity: str,
    has_tables: bool,
    has_images: bool,
    page_count,
    parsing_time_ms: int,
    warnings: list,
    markdown=None,
) -> dict:
    """Create the HITL result dict in a consistent shape."""
    return {
        "raw_markdown": markdown,
        "markdown_storage_path": None,
        "hitl_required": True,
        "status": "hitl_pending",
        "current_stage": "stage1_document_parser",
        "parser_used": parser_name,
        "parser_quality_score": None,
        "doc_complexity": complexity,
        "has_tables": has_tables,
        "has_images": has_images,
        "page_count": page_count,
        "parsing_time_ms": parsing_time_ms,
        "parser_warnings": warnings,
        "fallback_used": False,
        "image_refs": None,
        "image_data": None,
    }


# ---------------------------------------------------------------------------
# Stage 1 node function (Document Parser Agent)
# ---------------------------------------------------------------------------

async def document_parser_agent(
    state: "DocPipelineState",
    storage: "Storage",
) -> dict:
    """
    Document Parser Agent — 6-step flow:
      [1] Diagnose the document (3-second timeout via asyncio.wait_for)
      [2] Select a parser (_select_parser)
      [3] Run the conversion (_extract_markdown, measures parsing_time_ms)
      [4] Compute the quality score (_calculate_quality_score, rule-based)
      [5] Branch on the score (>= 80: pass / 60~79: Gemini correction / < 40: HITL)
      [6] Save to GCS/local + return state
    """
    file_path = state["file_path"]
    file_type = state["file_type"].lower().lstrip(".")
    doc_id = state["doc_id"]

    logger.info("Stage 1 started", extra={"doc_id": doc_id, "file_type": file_type})

    # [1] Diagnose the document (10-second timeout — includes table detection in complex PDFs)
    try:
        diagnosis = await asyncio.wait_for(
            asyncio.to_thread(_diagnose_document, file_path, file_type),
            timeout=10.0,
        )
    except asyncio.TimeoutError:
        logger.warning("Document diagnosis timed out — falling back to LOW complexity", extra={"doc_id": doc_id})
        diagnosis = {"complexity": "LOW", "has_tables": False, "has_images": False,
                     "page_count": None, "image_ratio": 0.0}

    complexity = diagnosis["complexity"]
    has_tables = diagnosis["has_tables"]
    has_images = diagnosis["has_images"]
    page_count = diagnosis.get("page_count")

    # [2] Select a parser
    try:
        parser_name = _select_parser(file_type, complexity)
    except ValueError as e:
        logger.error("Parser selection failed", extra={"doc_id": doc_id, "error": str(e)})
        return {
            "raw_markdown": None,
            "markdown_storage_path": None,
            "status": "failed",
            "error": f"Stage1 변환 실패: {e}",
            "current_stage": "stage1_document_parser",
            "parser_used": None,
            "parser_quality_score": None,
            "doc_complexity": complexity,
            "has_tables": has_tables,
            "has_images": has_images,
            "page_count": page_count,
            "parsing_time_ms": 0,
            "parser_warnings": [],
            "fallback_used": False,
            "image_refs": None,
            "image_data": None,
        }

    if parser_name == "hitl_required":
        logger.warning("HIGH complexity PDF — straight to HITL", extra={"doc_id": doc_id})
        return _make_hitl_result(
            parser_name, complexity, has_tables, has_images, page_count, 0,
            ["HIGH complexity PDF: UPSTAGE_API_KEY 미설정"],
        )

    # [3] Run the conversion
    t0 = time.monotonic()

    # Upstage path: convert after checking the daily limit (HIGH complexity PDFs only)
    if parser_name == "upstage":
        if not _check_upstage_daily_limit():
            logger.warning("Upstage daily limit exceeded — HITL", extra={"doc_id": doc_id})
            return _make_hitl_result(
                parser_name, complexity, has_tables, has_images, page_count, 0,
                [f"Upstage 일일 한도 초과 ({os.getenv('UPSTAGE_DAILY_LIMIT', '100')}회) — 수동 처리 필요"],
            )
        try:
            markdown = await _convert_with_upstage(file_path)
            logger.info("Upstage conversion done", extra={"doc_id": doc_id})
        except Exception as e:
            logger.error("Upstage conversion failed", extra={"doc_id": doc_id, "error": str(e)})
            return {
                "raw_markdown": None,
                "markdown_storage_path": None,
                "status": "failed",
                "error": f"Stage1 Upstage 변환 실패: {e}",
                "current_stage": "stage1_document_parser",
                "parser_used": parser_name,
                "parser_quality_score": None,
                "doc_complexity": complexity,
                "has_tables": has_tables,
                "has_images": has_images,
                "page_count": page_count,
                "parsing_time_ms": 0,
                "parser_warnings": [],
                "fallback_used": False,
                "image_refs": None,
                "image_data": None,
            }

    elif parser_name == "pymupdf":
        # PDF Agent loop: observe quality → switch parsers autonomously if below threshold
        markdown, parser_name, quality_loop_score = await _parse_with_quality_loop(
            file_path, file_type
        )
        if parser_name == "hitl_required":
            parsing_time_ms = int((time.monotonic() - t0) * 1000)
            return _make_hitl_result(
                "hitl_required", complexity, has_tables, has_images, page_count,
                parsing_time_ms, ["모든 파서 품질 기준 미달"],
            )

    elif parser_name == "python_docx":
        # DOCX Agent loop: switch python_docx → unstructured autonomously by quality
        markdown, parser_name, quality_loop_score = await _parse_with_quality_loop(
            file_path, file_type
        )
        if parser_name == "hitl_required":
            parsing_time_ms = int((time.monotonic() - t0) * 1000)
            return _make_hitl_result(
                "hitl_required", complexity, has_tables, has_images, page_count,
                parsing_time_ms, ["DOCX 모든 파서 품질 기준 미달"],
            )

    else:
        try:
            markdown = await _extract_markdown(file_path, file_type)
        except Exception as e:
            logger.error("Markdown conversion failed", extra={"doc_id": doc_id, "error": str(e)})
            return {
                "raw_markdown": None,
                "markdown_storage_path": None,
                "status": "failed",
                "error": f"Stage1 변환 실패: {e}",
                "current_stage": "stage1_document_parser",
                "parser_used": parser_name,
                "parser_quality_score": None,
                "doc_complexity": complexity,
                "has_tables": has_tables,
                "has_images": has_images,
                "page_count": page_count,
                "parsing_time_ms": 0,
                "parser_warnings": [],
                "fallback_used": False,
                "image_refs": None,
                "image_data": None,
            }

    parsing_time_ms = int((time.monotonic() - t0) * 1000)
    warnings: list[str] = []

    # [4] Compute the quality score (rule-based, no LLM)
    try:
        file_size_bytes = os.path.getsize(file_path)
    except Exception:
        file_size_bytes = 0

    quality_score = _calculate_quality_score(
        markdown, file_type, has_tables, has_images, file_size_bytes
    )

    # [5] Branch on the score
    if quality_score < 40:
        logger.warning(
            f"Quality score {quality_score}/100 < 40 -> HITL",
            extra={"doc_id": doc_id},
        )
        warnings.append(f"품질 점수 미달: {quality_score}/100 (임계값 40)")
        return _make_hitl_result(
            parser_name, complexity, has_tables, has_images, page_count,
            parsing_time_ms, warnings, markdown=markdown,
        )
    elif quality_score < 60:
        logger.info(f"Quality score {quality_score}/100 — passed with a warning", extra={"doc_id": doc_id})
        warnings.append(f"품질 주의: {quality_score}/100")
    elif quality_score < 80:
        logger.info(f"Quality score {quality_score}/100 — Gemini format correction", extra={"doc_id": doc_id})
        markdown = await _gemini_format_correct(markdown)

    # [6] Save
    storage_path = f"markdown/{doc_id}/raw.md"
    await storage.save(storage_path, markdown.encode("utf-8"))

    # [7] Extract page images and save to GCS immediately (so originals can be viewed during HITL)
    page_image_paths: list[str] = []
    if file_type == "pdf":
        try:
            page_images = await asyncio.to_thread(_extract_page_images_pdf, file_path)
            for item in page_images:
                path = f"images/{doc_id}/page_{item['page_number']}.png"
                await storage.save(path, item["image_bytes"])
                page_image_paths.append(path)
        except Exception as e:
            logger.warning(f"Failed to extract/save PDF page images (ignored): {e}", extra={"doc_id": doc_id})
    elif file_type in ("docx", "pptx"):
        try:
            page_images = await asyncio.to_thread(_extract_page_images_docx, file_path)
            for item in page_images:
                path = f"images/{doc_id}/page_{item['page_number']}.png"
                await storage.save(path, item["image_bytes"])
                page_image_paths.append(path)
        except Exception as e:
            logger.warning(
                f"Failed to extract/save {file_type.upper()} page images (ignored, LibreOffice required): {e}",
                extra={"doc_id": doc_id},
            )

    logger.info(
        "Stage 1 done",
        extra={"doc_id": doc_id, "parser": parser_name,
               "quality_score": quality_score, "parsing_time_ms": parsing_time_ms,
               "page_images_count": len(page_image_paths)},
    )

    return {
        "raw_markdown": markdown,
        "markdown_storage_path": storage_path,
        "current_stage": "stage1_document_parser",
        "parser_used": parser_name,
        "parser_quality_score": quality_score,
        "doc_complexity": complexity,
        "has_tables": has_tables,
        "has_images": has_images,
        "page_count": page_count,
        "parsing_time_ms": parsing_time_ms,
        "parser_warnings": warnings,
        "fallback_used": False,
        "image_refs": None,
        "image_data": None,
        "page_images": None,
        "page_image_paths": page_image_paths,
    }


async def _extract_markdown(file_path: str, file_type: str) -> str:
    """Choose the appropriate conversion method for the file format."""

    if file_type in ("txt", "md"):
        # Run sync I/O in a thread pool to avoid blocking the event loop
        return await asyncio.to_thread(_read_text_file, file_path)

    if file_type == "docx":
        return await asyncio.to_thread(_convert_docx_with_python_docx, file_path)

    if file_type == "pptx":
        markdown, _ = await asyncio.to_thread(
            _convert_with_unstructured, file_path, file_type
        )
        return markdown

    if file_type == "pdf":
        # 1st: PyMuPDF (fast, no model download, best for text-based PDFs)
        markdown, image_ratio = await asyncio.to_thread(_convert_pdf_with_pymupdf, file_path)

        # If there is little text, retry with unstructured fast
        _short_text = len(markdown.strip()) < 200
        if _short_text:
            logger.info("Not enough text from PyMuPDF — retrying with unstructured fast", extra={"file_path": file_path})
            try:
                markdown, image_ratio = await asyncio.to_thread(
                    _convert_with_unstructured, file_path, file_type
                )
                _short_text = len(markdown.strip()) < 200
            except Exception as e:
                logger.warning(f"unstructured retry failed: {e}", extra={"file_path": file_path})

        # If the image ratio is high or there is still little text, reconvert with Gemini Multimodal
        if (image_ratio >= GEMINI_FALLBACK_IMAGE_RATIO or _short_text) and os.getenv("GOOGLE_API_KEY", ""):
            logger.info(
                f"PDF image ratio {image_ratio:.1%} — using the Gemini Multimodal fallback",
                extra={"file_path": file_path},
            )
            try:
                return await _convert_pdf_with_gemini(file_path)
            except Exception as e:
                logger.warning(
                    f"Gemini fallback failed, using the existing extraction result: {e}",
                    extra={"file_path": file_path},
                )

        return markdown

    raise ValueError(f"Unsupported file type: {file_type}")


# ---------------------------------------------------------------------------
# Page image extraction (for multimodal RAG)
# ---------------------------------------------------------------------------

def _render_slide_to_png(slide) -> bytes:
    """Extract PNG bytes from a python-pptx Slide.

    Returns the first image blob if the slide has an image shape;
    otherwise returns a minimal PNG header, only so the storage path can be tracked.
    """
    for shape in slide.shapes:
        if shape.shape_type == 13:  # MSO_SHAPE_TYPE.PICTURE
            return shape.image.blob
    # Slide without images — minimal PNG header for path tracking
    return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"\x00" * 17


def _extract_page_images_pdf(file_path: str, dpi: int = 150) -> list[dict]:
    """Convert PDF pages to a list of PNG bytes.

    Returns:
        [{"page_number": 1, "image_bytes": b"..."}, ...]  (1-indexed)
    """
    import fitz  # PyMuPDF

    result: list[dict] = []
    with fitz.open(file_path) as doc:
        for i, page in enumerate(doc):
            mat = fitz.Matrix(dpi / 72, dpi / 72)
            pixmap = page.get_pixmap(matrix=mat)
            result.append({
                "page_number": i + 1,
                "image_bytes": pixmap.tobytes("png"),
            })
    return result


def _extract_page_images_pptx(file_path: str) -> list[dict]:
    """Convert PPTX slides to a list of PNG bytes.

    Returns:
        [{"page_number": 1, "image_bytes": b"..."}, ...]  (1-indexed)
    """
    import pptx

    prs = pptx.Presentation(file_path)
    result: list[dict] = []
    for i, slide in enumerate(prs.slides):
        result.append({
            "page_number": i + 1,
            "image_bytes": _render_slide_to_png(slide),
        })
    return result


def _convert_to_pdf_with_libreoffice(file_path: str) -> tuple[str, str]:
    """Convert DOCX/PPTX to PDF with headless LibreOffice.

    Returns:
        (pdf_path, tmp_dir) — the caller must clean up tmp_dir with shutil.rmtree.
    Raises:
        RuntimeError: when the LibreOffice conversion fails
    """
    tmp_dir = tempfile.mkdtemp()
    result = subprocess.run(
        ["libreoffice", "--headless", "--convert-to", "pdf", "--outdir", tmp_dir, file_path],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        raise RuntimeError(f"LibreOffice conversion failed (code={result.returncode}): {result.stderr}")

    pdf_name = Path(file_path).stem + ".pdf"
    pdf_path = os.path.join(tmp_dir, pdf_name)
    if not os.path.exists(pdf_path):
        raise RuntimeError(f"No PDF output file from LibreOffice: {pdf_path}")

    return pdf_path, tmp_dir


def _extract_page_images_docx(file_path: str, dpi: int = 150) -> list[dict]:
    """Convert DOCX/PPTX to PDF with LibreOffice, then extract page images.

    RuntimeError propagates if LibreOffice is not available.

    Returns:
        [{"page_number": 1, "image_bytes": b"..."}, ...]  (1-indexed)
    """
    pdf_path, tmp_dir = _convert_to_pdf_with_libreoffice(file_path)
    try:
        return _extract_page_images_pdf(pdf_path, dpi=dpi)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
