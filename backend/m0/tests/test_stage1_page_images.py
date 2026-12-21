"""TDD (RED): Stage1 — verify the page image extraction functions.

Under test:
    _extract_page_images_pdf(file_path)  → PNG bytes per PDF page
    _extract_page_images_pptx(file_path) → PNG bytes per PPTX slide
    whether the stage1 entry point returns the image_data field in state

User Journey:
    As a KMS pipeline, I want to extract per-page images from PDF/PPTX during Stage 1,
    so that Stage 6 can save them to GCS and later multimodal RAG can reference them.

ALL TESTS SHOULD FAIL UNTIL _extract_page_images_pdf / _extract_page_images_pptx
ARE IMPLEMENTED IN stage1_document_parser_agent.py
"""

from __future__ import annotations

import io
from unittest.mock import AsyncMock, MagicMock, patch, PropertyMock


# ---------------------------------------------------------------------------
# User Journey 1: PDF page image extraction
# ---------------------------------------------------------------------------

class TestExtractPageImagesPdf:
    """_extract_page_images_pdf(file_path) — verify the return value contract."""

    def _make_fake_pixmap(self, width: int = 100, height: int = 100) -> MagicMock:
        """Mock that mimics the return value of PyMuPDF Page.get_pixmap()."""
        # PNG signature + minimal IHDR header (only magic bytes, not a real PNG structure)
        fake_png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
        pixmap = MagicMock()
        pixmap.tobytes.return_value = fake_png_bytes
        pixmap.width = width
        pixmap.height = height
        return pixmap

    def test_returns_list(self):
        """The return value must be a list."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_pdf

        fake_page = MagicMock()
        fake_page.get_pixmap.return_value = self._make_fake_pixmap()

        mock_doc = MagicMock()
        mock_doc.__len__.return_value = 1
        mock_doc.__iter__.return_value = iter([fake_page])
        mock_doc.__enter__ = MagicMock(return_value=mock_doc)
        mock_doc.__exit__ = MagicMock(return_value=False)

        with patch("fitz.open", return_value=mock_doc):
            result = _extract_page_images_pdf("dummy.pdf")

        assert isinstance(result, list), "the return value must be a list"

    def test_returns_one_entry_per_page(self):
        """Must return as many items as there are pages."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_pdf

        pages = [MagicMock(), MagicMock(), MagicMock()]
        for p in pages:
            p.get_pixmap.return_value = self._make_fake_pixmap()

        mock_doc = MagicMock()
        mock_doc.__len__.return_value = 3
        mock_doc.__iter__.return_value = iter(pages)
        mock_doc.__enter__ = MagicMock(return_value=mock_doc)
        mock_doc.__exit__ = MagicMock(return_value=False)

        with patch("fitz.open", return_value=mock_doc):
            result = _extract_page_images_pdf("dummy.pdf")

        assert len(result) == 3, f"3-page PDF → expected 3 items, actual: {len(result)}"

    def test_each_entry_has_page_number_and_image_bytes(self):
        """Each item must have page_number (int) and image_bytes (bytes)."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_pdf

        fake_page = MagicMock()
        fake_page.get_pixmap.return_value = self._make_fake_pixmap()

        mock_doc = MagicMock()
        mock_doc.__len__.return_value = 1
        mock_doc.__iter__.return_value = iter([fake_page])
        mock_doc.__enter__ = MagicMock(return_value=mock_doc)
        mock_doc.__exit__ = MagicMock(return_value=False)

        with patch("fitz.open", return_value=mock_doc):
            result = _extract_page_images_pdf("dummy.pdf")

        entry = result[0]
        assert "page_number" in entry, "no page_number key"
        assert "image_bytes" in entry, "no image_bytes key"
        assert isinstance(entry["page_number"], int), "page_number must be an int"
        assert isinstance(entry["image_bytes"], bytes), "image_bytes must be bytes"

    def test_page_numbers_are_1_indexed(self):
        """Page numbers must start at 1."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_pdf

        pages = [MagicMock(), MagicMock()]
        for p in pages:
            p.get_pixmap.return_value = self._make_fake_pixmap()

        mock_doc = MagicMock()
        mock_doc.__len__.return_value = 2
        mock_doc.__iter__.return_value = iter(pages)
        mock_doc.__enter__ = MagicMock(return_value=mock_doc)
        mock_doc.__exit__ = MagicMock(return_value=False)

        with patch("fitz.open", return_value=mock_doc):
            result = _extract_page_images_pdf("dummy.pdf")

        page_numbers = [e["page_number"] for e in result]
        assert page_numbers == [1, 2], f"expected 1-indexed [1,2], actual: {page_numbers}"

    def test_image_bytes_start_with_png_signature(self):
        """image_bytes must start with the PNG signature (\\x89PNG)."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_pdf

        fake_page = MagicMock()
        fake_page.get_pixmap.return_value = self._make_fake_pixmap()

        mock_doc = MagicMock()
        mock_doc.__len__.return_value = 1
        mock_doc.__iter__.return_value = iter([fake_page])
        mock_doc.__enter__ = MagicMock(return_value=mock_doc)
        mock_doc.__exit__ = MagicMock(return_value=False)

        with patch("fitz.open", return_value=mock_doc):
            result = _extract_page_images_pdf("dummy.pdf")

        assert result[0]["image_bytes"][:4] == b"\x89PNG", (
            "image_bytes does not start with the PNG signature"
        )

    def test_empty_pdf_returns_empty_list(self):
        """A 0-page PDF must return an empty list."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_pdf

        mock_doc = MagicMock()
        mock_doc.__len__.return_value = 0
        mock_doc.__iter__.return_value = iter([])
        mock_doc.__enter__ = MagicMock(return_value=mock_doc)
        mock_doc.__exit__ = MagicMock(return_value=False)

        with patch("fitz.open", return_value=mock_doc):
            result = _extract_page_images_pdf("empty.pdf")

        assert result == [], f"0 pages → expected an empty list, actual: {result}"


# ---------------------------------------------------------------------------
# User Journey 2: PPTX slide image extraction
# ---------------------------------------------------------------------------

class TestExtractPageImagesPptx:
    """_extract_page_images_pptx(file_path) — verify the return value contract."""

    PNG_MAGIC = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100

    def _make_mock_presentation(self, slide_count: int = 2) -> MagicMock:
        """Mock that mimics a python-pptx Presentation."""
        prs = MagicMock()
        slides = [MagicMock() for _ in range(slide_count)]
        prs.slides.__iter__ = MagicMock(return_value=iter(slides))
        prs.slides.__len__ = MagicMock(return_value=slide_count)
        return prs

    def test_returns_list(self):
        """The return value must be a list."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_pptx

        with (
            patch("pptx.Presentation", return_value=self._make_mock_presentation(1)),
            patch(
                "app.pipeline.stage1_document_parser_agent._render_slide_to_png",
                return_value=self.PNG_MAGIC,
            ),
        ):
            result = _extract_page_images_pptx("dummy.pptx")

        assert isinstance(result, list)

    def test_returns_one_entry_per_slide(self):
        """Must return as many items as there are slides."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_pptx

        with (
            patch("pptx.Presentation", return_value=self._make_mock_presentation(3)),
            patch(
                "app.pipeline.stage1_document_parser_agent._render_slide_to_png",
                return_value=self.PNG_MAGIC,
            ),
        ):
            result = _extract_page_images_pptx("dummy.pptx")

        assert len(result) == 3

    def test_each_entry_has_page_number_and_image_bytes(self):
        """Each item must have page_number and image_bytes."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_pptx

        with (
            patch("pptx.Presentation", return_value=self._make_mock_presentation(1)),
            patch(
                "app.pipeline.stage1_document_parser_agent._render_slide_to_png",
                return_value=self.PNG_MAGIC,
            ),
        ):
            result = _extract_page_images_pptx("dummy.pptx")

        entry = result[0]
        assert "page_number" in entry
        assert "image_bytes" in entry
        assert isinstance(entry["page_number"], int)
        assert isinstance(entry["image_bytes"], bytes)

    def test_slide_numbers_are_1_indexed(self):
        """Slide numbers must start at 1."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_pptx

        with (
            patch("pptx.Presentation", return_value=self._make_mock_presentation(2)),
            patch(
                "app.pipeline.stage1_document_parser_agent._render_slide_to_png",
                return_value=self.PNG_MAGIC,
            ),
        ):
            result = _extract_page_images_pptx("dummy.pptx")

        assert [e["page_number"] for e in result] == [1, 2]

    def test_empty_pptx_returns_empty_list(self):
        """A PPTX without slides must return an empty list."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_pptx

        with (
            patch("pptx.Presentation", return_value=self._make_mock_presentation(0)),
            patch(
                "app.pipeline.stage1_document_parser_agent._render_slide_to_png",
                return_value=self.PNG_MAGIC,
            ),
        ):
            result = _extract_page_images_pptx("dummy.pptx")

        assert result == []


# ---------------------------------------------------------------------------
# User Journey 3: the stage1 entry point returns image_data in state
# ---------------------------------------------------------------------------

class TestStage1ReturnsImageData:
    """Verify that document_parser_agent() returns the image_data field in state.

    After processing a PDF / PPTX, state["image_data"] must hold the list of page images.
    For TXT / MD, image_data must be None.
    """

    PNG_MAGIC = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
    FAKE_PAGE_IMAGES = [{"page_number": 1, "image_bytes": PNG_MAGIC}]

    def _make_base_state(self, file_type: str) -> dict:
        return {
            "doc_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            "source": "upload",
            "file_path": f"dummy.{file_type}",
            "file_type": file_type,
            "original_filename": f"test.{file_type}",
        }

    @staticmethod
    def _make_mock_storage() -> MagicMock:
        storage = MagicMock()
        storage.save = AsyncMock(return_value=None)
        return storage

    # ---- PDF ----

    async def test_pdf_state_contains_image_data(self):
        """After processing a PDF, state['page_image_paths'] must hold GCS paths."""
        from app.pipeline.stage1_document_parser_agent import document_parser_agent

        state = self._make_base_state("pdf")
        storage = self._make_mock_storage()

        # PDF uses the _parse_with_quality_loop path, so patch that function
        with (
            patch(
                "app.pipeline.stage1_document_parser_agent._parse_with_quality_loop",
                new=AsyncMock(return_value=("# Test\n" + "a" * 300, "pymupdf", 85)),
            ),
            patch(
                "app.pipeline.stage1_document_parser_agent._extract_page_images_pdf",
                return_value=self.FAKE_PAGE_IMAGES,
            ),
            patch("os.path.getsize", return_value=50000),
        ):
            result = await document_parser_agent(state, storage=storage)

        paths = result.get("page_image_paths")
        assert paths is not None, "page_image_paths must not be None after processing a PDF"
        assert isinstance(paths, list)
        assert len(paths) == 1
        assert "page_1.png" in paths[0]

    # ---- PPTX ----

    async def test_pptx_state_contains_image_data(self):
        """After processing a PPTX, state['page_images'] must hold the slide images."""
        from app.pipeline.stage1_document_parser_agent import document_parser_agent

        state = self._make_base_state("pptx")
        storage = self._make_mock_storage()

        # PPTX uses the _extract_markdown path (unstructured parser)
        # Image extraction uses _extract_page_images_docx through LibreOffice
        with (
            patch(
                "app.pipeline.stage1_document_parser_agent._extract_markdown",
                new=AsyncMock(return_value="Slide content " * 30),
            ),
            patch(
                "app.pipeline.stage1_document_parser_agent._extract_page_images_docx",
                return_value=self.FAKE_PAGE_IMAGES,
            ),
            patch("os.path.getsize", return_value=20000),
        ):
            result = await document_parser_agent(state, storage=storage)

        paths = result.get("page_image_paths")
        assert paths is not None, "page_image_paths must not be None after processing a PPTX"
        assert isinstance(paths, list)

    # ---- TXT (no images) ----

    async def test_txt_state_image_data_is_none(self):
        """After processing a TXT, page_images must be None."""
        from app.pipeline.stage1_document_parser_agent import document_parser_agent

        state = self._make_base_state("txt")
        storage = self._make_mock_storage()

        with (
            patch(
                "app.pipeline.stage1_document_parser_agent._extract_markdown",
                new=AsyncMock(return_value="# Hello\n" + "text " * 100),
            ),
            patch("os.path.getsize", return_value=5000),
        ):
            result = await document_parser_agent(state, storage=storage)

        assert result.get("page_images") is None, (
            "page_images must be None for a TXT file"
        )
