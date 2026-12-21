"""
TDD RED: multimodal RAG — load GCS images + generate Gemini multimodal answers

C-1: _load_page_image()  — load image bytes from GCS
C-2: _collect_page_images() — collect deduplicated images from chunks
C-3: _generate_answer() — add the page_images parameter + multimodal Gemini call
C-4: chat endpoint — connect _collect_page_images → _generate_answer
"""
from __future__ import annotations

import base64
import pytest
from unittest.mock import AsyncMock, MagicMock, patch, call


# ---------------------------------------------------------------------------
# C-1: _load_page_image
# ---------------------------------------------------------------------------

class TestLoadPageImage:
    """_load_page_image(path) — load image bytes from GCS."""

    @pytest.mark.asyncio
    async def test_returns_bytes_for_valid_path(self):
        """Returns bytes for a valid GCS path."""
        from app.routes.chat_routes import _load_page_image

        fake_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20
        mock_storage = AsyncMock()
        mock_storage.load = AsyncMock(return_value=fake_bytes)

        with patch("app.routes.chat_routes._get_storage", return_value=mock_storage):
            result = await _load_page_image("images/doc-abc/page_1.png")

        assert result == fake_bytes

    @pytest.mark.asyncio
    async def test_returns_none_for_none_path(self):
        """Returns None if path is None."""
        from app.routes.chat_routes import _load_page_image

        result = await _load_page_image(None)
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_for_empty_path(self):
        """Returns None if path is an empty string."""
        from app.routes.chat_routes import _load_page_image

        result = await _load_page_image("")
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_gcs_error(self):
        """Returns None when the GCS load fails (graceful degradation)."""
        from app.routes.chat_routes import _load_page_image

        mock_storage = AsyncMock()
        mock_storage.load = AsyncMock(side_effect=FileNotFoundError("GCS 404"))

        with patch("app.routes.chat_routes._get_storage", return_value=mock_storage):
            result = await _load_page_image("images/doc-abc/page_1.png")

        assert result is None

    @pytest.mark.asyncio
    async def test_calls_storage_load_with_correct_path(self):
        """Calls storage.load() with the exact path."""
        from app.routes.chat_routes import _load_page_image

        mock_storage = AsyncMock()
        mock_storage.load = AsyncMock(return_value=b"PNG")

        with patch("app.routes.chat_routes._get_storage", return_value=mock_storage):
            await _load_page_image("images/doc-xyz/page_3.png")

        mock_storage.load.assert_called_once_with("images/doc-xyz/page_3.png")


# ---------------------------------------------------------------------------
# C-2: _collect_page_images
# ---------------------------------------------------------------------------

class TestCollectPageImages:
    """_collect_page_images(chunks) — collect images after deduplication."""

    @pytest.mark.asyncio
    async def test_returns_list_of_bytes(self):
        """Returns a list of bytes from chunks that have images."""
        from app.routes.chat_routes import _collect_page_images

        chunks = [
            {"metadata": {"page_image_path": "images/doc/page_1.png"}},
            {"metadata": {"page_image_path": "images/doc/page_2.png"}},
        ]
        fake_img = b"PNG"

        with patch("app.routes.chat_routes._load_page_image", new=AsyncMock(return_value=fake_img)):
            result = await _collect_page_images(chunks)

        assert len(result) == 2
        assert all(r == fake_img for r in result)

    @pytest.mark.asyncio
    async def test_deduplicates_same_page_image_path(self):
        """If several chunks share a page_image_path, it is loaded only once."""
        from app.routes.chat_routes import _collect_page_images

        chunks = [
            {"metadata": {"page_image_path": "images/doc/page_1.png"}},
            {"metadata": {"page_image_path": "images/doc/page_1.png"}},  # duplicate
            {"metadata": {"page_image_path": "images/doc/page_2.png"}},
        ]

        load_mock = AsyncMock(return_value=b"PNG")
        with patch("app.routes.chat_routes._load_page_image", new=load_mock):
            result = await _collect_page_images(chunks)

        assert len(result) == 2
        assert load_mock.call_count == 2

    @pytest.mark.asyncio
    async def test_skips_chunks_without_page_image_path(self):
        """Skips chunks without page_image_path in metadata."""
        from app.routes.chat_routes import _collect_page_images

        chunks = [
            {"metadata": {"page_image_path": "images/doc/page_1.png"}},
            {"metadata": {}},
            {"source_type": "neo4j"},  # no metadata
        ]

        with patch("app.routes.chat_routes._load_page_image", new=AsyncMock(return_value=b"PNG")):
            result = await _collect_page_images(chunks)

        assert len(result) == 1

    @pytest.mark.asyncio
    async def test_skips_failed_image_loads(self):
        """Chunks whose image fails to load (returns None) are excluded from the result."""
        from app.routes.chat_routes import _collect_page_images

        chunks = [
            {"metadata": {"page_image_path": "images/doc/page_1.png"}},
            {"metadata": {"page_image_path": "images/doc/page_2.png"}},
        ]

        async def mock_load(path):
            if "page_1" in path:
                return b"PNG"
            return None  # page_2 fails to load

        with patch("app.routes.chat_routes._load_page_image", new=mock_load):
            result = await _collect_page_images(chunks)

        assert len(result) == 1

    @pytest.mark.asyncio
    async def test_returns_empty_list_for_empty_chunks(self):
        """Returns an empty list if there are no chunks."""
        from app.routes.chat_routes import _collect_page_images

        result = await _collect_page_images([])
        assert result == []


# ---------------------------------------------------------------------------
# C-3: multimodal extension of _generate_answer
# ---------------------------------------------------------------------------

class TestGenerateAnswerMultimodal:
    """_generate_answer() accepts page_images and calls Gemini in multimodal mode."""

    @pytest.mark.asyncio
    async def test_signature_accepts_page_images_param(self):
        """_generate_answer accepts the page_images parameter."""
        import inspect
        from app.routes.chat_routes import _generate_answer

        sig = inspect.signature(_generate_answer)
        assert "page_images" in sig.parameters, \
            "_generate_answer must accept page_images parameter"

    @pytest.mark.asyncio
    async def test_page_images_defaults_to_empty_list(self):
        """page_images defaults to an empty list (backward compatible)."""
        import inspect
        from app.routes.chat_routes import _generate_answer

        sig = inspect.signature(_generate_answer)
        default = sig.parameters["page_images"].default
        assert default == [] or default is inspect.Parameter.empty or default == None, \
            "page_images should have a default value"

    @pytest.mark.asyncio
    async def test_mock_llm_returns_string_with_images(self):
        """With USE_MOCK_LLM=true, returns a string even if page_images is given."""
        from app.routes.chat_routes import _generate_answer

        with patch("app.routes.chat_routes._USE_MOCK_LLM", True):
            result = await _generate_answer(
                "질문",
                "컨텍스트",
                page_images=[b"PNG1", b"PNG2"],
            )

        assert isinstance(result, str)

    @pytest.mark.asyncio
    async def test_gemini_called_with_image_parts_when_images_provided(self):
        """If page_images is given, the Gemini HumanMessage includes image parts."""
        from app.routes.chat_routes import _generate_answer

        captured_messages = []

        mock_llm = MagicMock()
        mock_response = MagicMock()
        mock_response.content = "Gemini 멀티모달 답변"
        mock_llm.ainvoke = AsyncMock(return_value=mock_response)

        def capture_llm(*args, **kwargs):
            return mock_llm

        fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20

        with patch("app.routes.chat_routes._USE_MOCK_LLM", False):
            with patch("app.routes.chat_routes.ChatGoogleGenerativeAI", side_effect=capture_llm):
                result = await _generate_answer(
                    "표에서 합계를 알려줘",
                    "문서 컨텍스트",
                    page_images=[fake_png],
                )

        assert result == "Gemini 멀티모달 답변"
        call_args = mock_llm.ainvoke.call_args[0][0]
        human_message = call_args[-1]
        # HumanMessage content must be a list (text + image_url parts)
        assert isinstance(human_message.content, list), \
            "HumanMessage content must be a list when images are provided"

    @pytest.mark.asyncio
    async def test_gemini_called_text_only_when_no_images(self):
        """Without page_images, keeps the existing text-only call."""
        from app.routes.chat_routes import _generate_answer

        mock_llm = MagicMock()
        mock_response = MagicMock()
        mock_response.content = "텍스트 전용 답변"
        mock_llm.ainvoke = AsyncMock(return_value=mock_response)

        with patch("app.routes.chat_routes._USE_MOCK_LLM", False):
            with patch("app.routes.chat_routes.ChatGoogleGenerativeAI", return_value=mock_llm):
                result = await _generate_answer("질문", "컨텍스트", page_images=[])

        assert result == "텍스트 전용 답변"
        call_args = mock_llm.ainvoke.call_args[0][0]
        human_message = call_args[-1]
        # Without images, content is a string
        assert isinstance(human_message.content, str), \
            "HumanMessage content must be str when no images"


# ---------------------------------------------------------------------------
# C-4: connect the chat endpoint
# ---------------------------------------------------------------------------

class TestChatEndpointMultimodal:
    """The chat endpoint connects _collect_page_images → _generate_answer."""

    @pytest.mark.asyncio
    async def test_collect_page_images_called_with_raw_chunks(self):
        """The chat handler calls _collect_page_images with raw_chunks."""
        from app.routes.chat_routes import chat, ChatRequest

        fake_chunks = [
            {
                "chunk_id": "c1",
                "content": "내용",
                "score": 0.9,
                "doc_title": "문서",
                "source_type": "pgvector",
                "metadata": {"page_image_path": "images/doc/page_1.png"},
            }
        ]

        collect_mock = AsyncMock(return_value=[b"PNG"])
        answer_mock = AsyncMock(return_value="멀티모달 답변")

        with patch("app.routes.chat_routes._classify_intent",
                   new=AsyncMock(return_value=MagicMock(intent="semantic", storages=["pgvector"]))):
            with patch("app.routes.chat_routes._query_pgvector",
                       new=AsyncMock(return_value=fake_chunks)):
                with patch("app.routes.chat_routes._collect_page_images", new=collect_mock):
                    with patch("app.routes.chat_routes._generate_answer", new=answer_mock):
                        with patch("app.routes.chat_routes._get_session_factory",
                                   return_value=MagicMock()):
                            req = ChatRequest(question="표를 설명해줘")
                            await chat(req)

        collect_mock.assert_called_once_with(fake_chunks)

    @pytest.mark.asyncio
    async def test_generate_answer_called_with_page_images(self):
        """The chat handler passes page_images to _generate_answer."""
        from app.routes.chat_routes import chat, ChatRequest

        fake_chunks = [{"chunk_id": "c1", "content": "내용", "score": 0.9,
                        "doc_title": "문서", "source_type": "pgvector", "metadata": {}}]
        fake_images = [b"PNG1", b"PNG2"]

        answer_mock = AsyncMock(return_value="답변")

        with patch("app.routes.chat_routes._classify_intent",
                   new=AsyncMock(return_value=MagicMock(intent="semantic", storages=["pgvector"]))):
            with patch("app.routes.chat_routes._query_pgvector",
                       new=AsyncMock(return_value=fake_chunks)):
                with patch("app.routes.chat_routes._collect_page_images",
                           new=AsyncMock(return_value=fake_images)):
                    with patch("app.routes.chat_routes._generate_answer", new=answer_mock):
                        with patch("app.routes.chat_routes._get_session_factory",
                                   return_value=MagicMock()):
                            req = ChatRequest(question="질문")
                            await chat(req)

        call_kwargs = answer_mock.call_args
        passed_images = call_kwargs[1].get("page_images") or (
            call_kwargs[0][2] if len(call_kwargs[0]) > 2 else None
        )
        assert passed_images == fake_images, \
            "_generate_answer must receive page_images from _collect_page_images"
