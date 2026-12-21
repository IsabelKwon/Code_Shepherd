"""TDD (RED): Stage1 — extract DOCX/PPTX page images with LibreOffice.

Under test:
    _convert_to_pdf_with_libreoffice(file_path) → (pdf_path, tmp_dir)
    _extract_page_images_docx(file_path)         → list[dict]
    whether state["page_images"] is included after document_parser_agent processes a DOCX

User Journey:
    As a KMS pipeline, I want to extract per-page images from DOCX/PPTX during Stage 1
    via LibreOffice conversion, so that SplitView can show the original document on the left.

ALL TESTS SHOULD FAIL UNTIL _convert_to_pdf_with_libreoffice / _extract_page_images_docx
ARE IMPLEMENTED IN stage1_document_parser_agent.py
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, call, patch


PNG_MAGIC = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
FAKE_PAGE_IMAGES = [
    {"page_number": 1, "image_bytes": PNG_MAGIC},
    {"page_number": 2, "image_bytes": PNG_MAGIC},
]


# ---------------------------------------------------------------------------
# User Journey 1: contract of the _convert_to_pdf_with_libreoffice function
# ---------------------------------------------------------------------------

class TestConvertToPdfWithLibreoffice:
    """Headless LibreOffice conversion function — return value and exception contract."""

    def test_function_exists(self):
        """The _convert_to_pdf_with_libreoffice function must exist."""
        from app.pipeline.stage1_document_parser_agent import _convert_to_pdf_with_libreoffice
        assert callable(_convert_to_pdf_with_libreoffice)

    def test_returns_tuple_of_pdf_path_and_tmp_dir(self):
        """On success, must return a (pdf_path: str, tmp_dir: str) tuple."""
        from app.pipeline.stage1_document_parser_agent import _convert_to_pdf_with_libreoffice

        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.stderr = ""

        with (
            patch("subprocess.run", return_value=mock_proc),
            patch("tempfile.mkdtemp", return_value="/tmp/lo_test"),
            patch("os.path.exists", return_value=True),
        ):
            result = _convert_to_pdf_with_libreoffice("/docs/test.docx")

        assert isinstance(result, tuple), "the return value must be a tuple"
        assert len(result) == 2, "the returned tuple must have length 2"
        pdf_path, tmp_dir = result
        assert isinstance(pdf_path, str), "pdf_path must be a str"
        assert isinstance(tmp_dir, str), "tmp_dir must be a str"
        assert pdf_path.endswith(".pdf"), "pdf_path must end with .pdf"

    def test_pdf_path_uses_original_stem(self):
        """The PDF file name must use the original file's stem."""
        from app.pipeline.stage1_document_parser_agent import _convert_to_pdf_with_libreoffice

        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.stderr = ""

        with (
            patch("subprocess.run", return_value=mock_proc),
            patch("tempfile.mkdtemp", return_value="/tmp/lo_test"),
            patch("os.path.exists", return_value=True),
        ):
            pdf_path, _ = _convert_to_pdf_with_libreoffice("/docs/my_report.docx")

        assert "my_report" in pdf_path, f"the PDF path does not contain the stem of the original file name: {pdf_path}"

    def test_raises_runtime_error_on_nonzero_exit(self):
        """Must raise RuntimeError when the LibreOffice conversion fails."""
        from app.pipeline.stage1_document_parser_agent import _convert_to_pdf_with_libreoffice
        import pytest

        mock_proc = MagicMock()
        mock_proc.returncode = 1
        mock_proc.stderr = "Error: file not found"

        with (
            patch("subprocess.run", return_value=mock_proc),
            patch("tempfile.mkdtemp", return_value="/tmp/lo_test"),
        ):
            with pytest.raises(RuntimeError, match="LibreOffice"):
                _convert_to_pdf_with_libreoffice("/docs/missing.docx")

    def test_calls_libreoffice_headless_with_convert_to_pdf(self):
        """subprocess.run must call libreoffice --headless --convert-to pdf."""
        from app.pipeline.stage1_document_parser_agent import _convert_to_pdf_with_libreoffice

        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.stderr = ""

        with (
            patch("subprocess.run", return_value=mock_proc) as mock_run,
            patch("tempfile.mkdtemp", return_value="/tmp/lo_test"),
            patch("os.path.exists", return_value=True),
        ):
            _convert_to_pdf_with_libreoffice("/docs/test.docx")

        args = mock_run.call_args[0][0]
        assert "libreoffice" in args[0], "the libreoffice command must be used"
        assert "--headless" in args, "the --headless flag is required"
        assert "--convert-to" in args, "the --convert-to flag is required"
        assert "pdf" in args, "the pdf conversion target is required"


# ---------------------------------------------------------------------------
# User Journey 2: contract of the _extract_page_images_docx function
# ---------------------------------------------------------------------------

class TestExtractPageImagesDocx:
    """_extract_page_images_docx(file_path) — extract DOCX images through LibreOffice."""

    def test_function_exists(self):
        """The _extract_page_images_docx function must exist."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_docx
        assert callable(_extract_page_images_docx)

    def test_returns_list(self):
        """The return value must be a list."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_docx

        with (
            patch(
                "app.pipeline.stage1_document_parser_agent._convert_to_pdf_with_libreoffice",
                return_value=("/tmp/test.pdf", "/tmp/tmpdir"),
            ),
            patch(
                "app.pipeline.stage1_document_parser_agent._extract_page_images_pdf",
                return_value=FAKE_PAGE_IMAGES,
            ),
            patch("shutil.rmtree"),
        ):
            result = _extract_page_images_docx("test.docx")

        assert isinstance(result, list), "the return value must be a list"

    def test_delegates_to_pdf_extractor(self):
        """After converting to PDF with LibreOffice, must delegate to _extract_page_images_pdf."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_docx

        with (
            patch(
                "app.pipeline.stage1_document_parser_agent._convert_to_pdf_with_libreoffice",
                return_value=("/tmp/test.pdf", "/tmp/tmpdir"),
            ) as mock_lo,
            patch(
                "app.pipeline.stage1_document_parser_agent._extract_page_images_pdf",
                return_value=FAKE_PAGE_IMAGES,
            ) as mock_pdf,
            patch("shutil.rmtree"),
        ):
            result = _extract_page_images_docx("test.docx")

        mock_lo.assert_called_once_with("test.docx")
        assert mock_pdf.call_args[0][0] == "/tmp/test.pdf", "pdf_path must be passed correctly"

    def test_cleans_up_tmp_dir_after_extraction(self):
        """Must delete tmp_dir after the conversion completes."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_docx

        with (
            patch(
                "app.pipeline.stage1_document_parser_agent._convert_to_pdf_with_libreoffice",
                return_value=("/tmp/test.pdf", "/tmp/tmpdir_cleanup"),
            ),
            patch(
                "app.pipeline.stage1_document_parser_agent._extract_page_images_pdf",
                return_value=FAKE_PAGE_IMAGES,
            ),
            patch("shutil.rmtree") as mock_rmtree,
        ):
            _extract_page_images_docx("test.docx")

        mock_rmtree.assert_called_once()
        args = mock_rmtree.call_args[0]
        assert "/tmp/tmpdir_cleanup" in args[0], "tmp_dir must be deleted"

    def test_cleans_up_tmp_dir_even_on_error(self):
        """Must delete tmp_dir even if an error occurs during PDF extraction."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_docx
        import pytest

        with (
            patch(
                "app.pipeline.stage1_document_parser_agent._convert_to_pdf_with_libreoffice",
                return_value=("/tmp/test.pdf", "/tmp/tmpdir_err"),
            ),
            patch(
                "app.pipeline.stage1_document_parser_agent._extract_page_images_pdf",
                side_effect=RuntimeError("PDF 추출 실패"),
            ),
            patch("shutil.rmtree") as mock_rmtree,
        ):
            with pytest.raises(RuntimeError):
                _extract_page_images_docx("test.docx")

        mock_rmtree.assert_called_once()

    def test_returns_correct_page_count(self):
        """The number of extracted pages must match the PDF conversion result."""
        from app.pipeline.stage1_document_parser_agent import _extract_page_images_docx

        three_pages = [
            {"page_number": i + 1, "image_bytes": PNG_MAGIC}
            for i in range(3)
        ]

        with (
            patch(
                "app.pipeline.stage1_document_parser_agent._convert_to_pdf_with_libreoffice",
                return_value=("/tmp/test.pdf", "/tmp/tmpdir"),
            ),
            patch(
                "app.pipeline.stage1_document_parser_agent._extract_page_images_pdf",
                return_value=three_pages,
            ),
            patch("shutil.rmtree"),
        ):
            result = _extract_page_images_docx("test.docx")

        assert len(result) == 3


# ---------------------------------------------------------------------------
# User Journey 3: document_parser_agent includes page_images when processing DOCX
# ---------------------------------------------------------------------------

class TestStage1DocxPageImages:
    """document_parser_agent() returns page_images in state after processing a DOCX."""

    PNG_MAGIC = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100

    def _make_base_state(self) -> dict:
        return {
            "doc_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            "source": "upload",
            "file_path": "dummy.docx",
            "file_type": "docx",
            "original_filename": "test.docx",
        }

    @staticmethod
    def _make_mock_storage() -> MagicMock:
        storage = MagicMock()
        storage.save = AsyncMock(return_value=None)
        return storage

    async def test_docx_state_contains_page_images(self):
        """After processing a DOCX, state['page_images'] must hold the page images."""
        from app.pipeline.stage1_document_parser_agent import document_parser_agent

        state = self._make_base_state()
        storage = self._make_mock_storage()
        fake_images = [{"page_number": 1, "image_bytes": self.PNG_MAGIC}]

        with (
            patch(
                "app.pipeline.stage1_document_parser_agent._extract_markdown",
                new=AsyncMock(return_value="# 제목\n\n" + "내용 " * 100),
            ),
            patch(
                "app.pipeline.stage1_document_parser_agent._extract_page_images_docx",
                return_value=fake_images,
            ),
            patch("os.path.getsize", return_value=30000),
        ):
            result = await document_parser_agent(state, storage=storage)

        paths = result.get("page_image_paths")
        assert paths is not None, "page_image_paths must not be None after processing a DOCX"
        assert isinstance(paths, list)
        assert len(paths) >= 1

    async def test_pptx_uses_libreoffice_extractor(self):
        """_extract_page_images_docx must be called when processing a PPTX."""
        from app.pipeline.stage1_document_parser_agent import document_parser_agent

        state = {
            "doc_id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            "source": "upload",
            "file_path": "dummy.pptx",
            "file_type": "pptx",
            "original_filename": "test.pptx",
        }
        storage = self._make_mock_storage()
        fake_images = [{"page_number": 1, "image_bytes": self.PNG_MAGIC}]

        with (
            patch(
                "app.pipeline.stage1_document_parser_agent._extract_markdown",
                new=AsyncMock(return_value="Slide content " * 30),
            ),
            patch(
                "app.pipeline.stage1_document_parser_agent._extract_page_images_docx",
                return_value=fake_images,
            ) as mock_extractor,
            patch("os.path.getsize", return_value=20000),
        ):
            result = await document_parser_agent(state, storage=storage)

        mock_extractor.assert_called_once_with("dummy.pptx")
        assert result.get("page_image_paths") is not None
