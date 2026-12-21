"""TDD (RED): Stage6 — checks saving page images to GCS + linking them in chunk metadata.

Under test:
    _save_page_images(doc_id, page_images, storage)
        → saves to GCS at images/{doc_id}/page_{n}.png and returns the list of paths
    _insert_embedding_rows(...) metadata includes page_image_path
    stage6_store() returns storage_paths["page_images"]

User Journey:
    As a KMS pipeline Stage 6, I want to upload per-page images extracted in Stage 1
    to GCS under images/{doc_id}/page_N.png, so that multimodal RAG can later fetch
    the image alongside the text chunk.

ALL TESTS SHOULD FAIL UNTIL:
    1. _save_page_images() is added to stage6_store.py
    2. _insert_embedding_rows() adds page_image_path to metadata
    3. stage6_store() calls _save_page_images and includes page_images in storage_paths
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, call, patch


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 20

DOC_ID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

FAKE_PAGE_IMAGES = [
    {"page_number": 1, "image_bytes": PNG_BYTES},
    {"page_number": 2, "image_bytes": PNG_BYTES},
    {"page_number": 3, "image_bytes": PNG_BYTES},
]


def _make_mock_storage() -> MagicMock:
    storage = MagicMock()
    storage.save = AsyncMock(return_value=None)
    return storage


# ---------------------------------------------------------------------------
# User Journey 1: _save_page_images — GCS path contract
# ---------------------------------------------------------------------------

class TestSavePageImages:
    """Return value and call contract of _save_page_images(doc_id, page_images, storage)."""

    async def test_returns_list_of_paths(self):
        """Must return the list of saved GCS paths."""
        from app.pipeline.stage6_store import _save_page_images

        storage = _make_mock_storage()
        paths = await _save_page_images(DOC_ID, FAKE_PAGE_IMAGES, storage)

        assert isinstance(paths, list), "the return value must be a list"
        assert len(paths) == 3, f"3 images → expected 3 paths, actual: {len(paths)}"

    async def test_paths_follow_naming_convention(self):
        """Paths must follow the images/{doc_id}/page_{n}.png pattern."""
        from app.pipeline.stage6_store import _save_page_images

        storage = _make_mock_storage()
        paths = await _save_page_images(DOC_ID, FAKE_PAGE_IMAGES[:1], storage)

        expected = f"images/{DOC_ID}/page_1.png"
        assert paths[0] == expected, f"path pattern mismatch: expected={expected}, actual={paths[0]}"

    async def test_all_pages_stored_with_correct_paths(self):
        """Every page must be saved to the correct path."""
        from app.pipeline.stage6_store import _save_page_images

        storage = _make_mock_storage()
        paths = await _save_page_images(DOC_ID, FAKE_PAGE_IMAGES, storage)

        expected = [
            f"images/{DOC_ID}/page_1.png",
            f"images/{DOC_ID}/page_2.png",
            f"images/{DOC_ID}/page_3.png",
        ]
        assert paths == expected

    async def test_storage_save_called_for_each_image(self):
        """storage.save must be called once per image."""
        from app.pipeline.stage6_store import _save_page_images

        storage = _make_mock_storage()
        await _save_page_images(DOC_ID, FAKE_PAGE_IMAGES, storage)

        assert storage.save.call_count == 3, (
            f"expected 3 storage.save calls, actual: {storage.save.call_count}"
        )

    async def test_storage_save_called_with_correct_bytes(self):
        """storage.save must receive the correct path and bytes."""
        from app.pipeline.stage6_store import _save_page_images

        storage = _make_mock_storage()
        await _save_page_images(DOC_ID, FAKE_PAGE_IMAGES[:1], storage)

        storage.save.assert_called_once_with(
            f"images/{DOC_ID}/page_1.png",
            PNG_BYTES,
        )

    async def test_empty_page_images_returns_empty_list(self):
        """Empty page_images → empty path list, storage.save not called."""
        from app.pipeline.stage6_store import _save_page_images

        storage = _make_mock_storage()
        paths = await _save_page_images(DOC_ID, [], storage)

        assert paths == []
        storage.save.assert_not_called()

    async def test_none_page_images_returns_empty_list(self):
        """page_images=None → empty path list."""
        from app.pipeline.stage6_store import _save_page_images

        storage = _make_mock_storage()
        paths = await _save_page_images(DOC_ID, None, storage)

        assert paths == []


# ---------------------------------------------------------------------------
# User Journey 2: _insert_embedding_rows — page_image_path metadata link
# ---------------------------------------------------------------------------

class TestInsertEmbeddingRowsPageImagePath:
    """Checks that chunk_embeddings.metadata includes page_image_path."""

    def _make_session(self) -> MagicMock:
        session = MagicMock()
        session.execute = AsyncMock()
        return session

    def _make_chunk_with_page(self, page_number: int) -> dict:
        return {
            "chunk_id": "chunk-uuid-0001",
            "chunk_type": "child",
            "content": "테스트 내용",
            "page_number": page_number,
            "section_header": "1. 개요",
        }

    async def test_metadata_includes_page_image_path_when_page_number_set(self):
        """A chunk with page_number must have page_image_path in its metadata."""
        from app.pipeline.stage6_store import _insert_embedding_rows

        session = self._make_session()
        chunk = self._make_chunk_with_page(2)
        rows = [(chunk, [0.1] * 1024)]
        metadata = {"category": "아키텍처", "team": "백엔드팀", "tags": []}

        await _insert_embedding_rows(
            session,
            rows,
            metadata,
            doc_id=DOC_ID,
        )

        assert session.execute.called, "session.execute must be called"
        call_args = session.execute.call_args
        embed_rows = call_args[0][1]  # Second positional argument
        row_metadata = json.loads(embed_rows[0]["metadata"])

        assert "page_image_path" in row_metadata, (
            "no page_image_path key in metadata"
        )
        expected_path = f"images/{DOC_ID}/page_2.png"
        assert row_metadata["page_image_path"] == expected_path, (
            f"page_image_path mismatch: expected={expected_path}, actual={row_metadata['page_image_path']}"
        )

    async def test_metadata_page_image_path_none_when_no_page_number(self):
        """A chunk without page_number must have page_image_path None."""
        from app.pipeline.stage6_store import _insert_embedding_rows

        session = self._make_session()
        chunk = {
            "chunk_id": "chunk-uuid-0002",
            "chunk_type": "child",
            "content": "내용",
            "page_number": None,
            "section_header": None,
        }
        rows = [(chunk, [0.1] * 1024)]
        metadata = {"category": "기타", "team": None, "tags": []}

        await _insert_embedding_rows(session, rows, metadata, doc_id=DOC_ID)

        call_args = session.execute.call_args
        embed_rows = call_args[0][1]
        row_metadata = json.loads(embed_rows[0]["metadata"])

        assert row_metadata.get("page_image_path") is None


# ---------------------------------------------------------------------------
# User Journey 3: stage6_store — returns storage_paths["page_images"]
# ---------------------------------------------------------------------------

class TestStage6StorePageImagePaths:
    """Checks that stage6_store() returns storage_paths including page_images."""

    def _make_minimal_state(self, with_page_images: bool = True) -> dict:
        state = {
            "doc_id": DOC_ID,
            "file_path": "/tmp/test.pdf",
            "file_type": "pdf",
            "original_filename": "test.pdf",
            "markdown_storage_path": f"markdown/{DOC_ID}/raw.md",
            "chunks": [],
            "metadata": {"category": "아키텍처", "team": None, "tags": []},
            "neo4j_entities": [],
            "neo4j_relations": [],
        }
        if with_page_images:
            state["page_images"] = FAKE_PAGE_IMAGES
        else:
            state["page_images"] = None
        return state

    def _make_mock_factory(self):
        factory = MagicMock()
        session = MagicMock()
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        session.execute = AsyncMock()
        session.commit = AsyncMock()
        session.begin = MagicMock()
        ctx = MagicMock()
        ctx.__aenter__ = AsyncMock(return_value=None)
        ctx.__aexit__ = AsyncMock(return_value=False)
        session.begin.return_value = ctx
        factory.return_value = session
        return factory, session

    async def test_storage_paths_contains_page_images_key(self):
        """The returned storage_paths must have a page_images key."""
        from app.pipeline.stage6_store import stage6_store

        factory, _ = self._make_mock_factory()
        storage = _make_mock_storage()
        state = self._make_minimal_state(with_page_images=True)

        with (
            patch("app.pipeline.stage6_store._precompute_embeddings", new=AsyncMock(return_value=([], "bge-m3"))),
            patch("app.pipeline.stage6_store._save_document", new=AsyncMock()),
            patch("app.pipeline.stage6_store._save_chunks", new=AsyncMock()),
            patch("app.pipeline.stage6_store._insert_embedding_rows", new=AsyncMock()),
            patch("app.pipeline.stage6_store._save_to_neo4j", new=AsyncMock(return_value=True)),
            patch("app.pipeline.stage6_store._save_page_images", new=AsyncMock(
                return_value=[f"images/{DOC_ID}/page_1.png"]
            )),
            patch("aiofiles.open"),
        ):
            result = await stage6_store(state, factory, storage)

        assert "storage_paths" in result
        assert "page_images" in result["storage_paths"], (
            "no page_images key in storage_paths"
        )

    async def test_storage_paths_page_images_is_list(self):
        """storage_paths['page_images'] must be a list."""
        from app.pipeline.stage6_store import stage6_store

        factory, _ = self._make_mock_factory()
        storage = _make_mock_storage()
        state = self._make_minimal_state(with_page_images=True)

        expected_paths = [f"images/{DOC_ID}/page_{i}.png" for i in range(1, 4)]

        with (
            patch("app.pipeline.stage6_store._precompute_embeddings", new=AsyncMock(return_value=([], "bge-m3"))),
            patch("app.pipeline.stage6_store._save_document", new=AsyncMock()),
            patch("app.pipeline.stage6_store._save_chunks", new=AsyncMock()),
            patch("app.pipeline.stage6_store._insert_embedding_rows", new=AsyncMock()),
            patch("app.pipeline.stage6_store._save_to_neo4j", new=AsyncMock(return_value=True)),
            patch("app.pipeline.stage6_store._save_page_images", new=AsyncMock(return_value=expected_paths)),
            patch("aiofiles.open"),
        ):
            result = await stage6_store(state, factory, storage)

        page_images_paths = result["storage_paths"]["page_images"]
        assert isinstance(page_images_paths, list)
        assert page_images_paths == expected_paths

    async def test_no_page_images_in_state_returns_empty_list(self):
        """If page_images=None in state, storage_paths['page_images'] must be []."""
        from app.pipeline.stage6_store import stage6_store

        factory, _ = self._make_mock_factory()
        storage = _make_mock_storage()
        state = self._make_minimal_state(with_page_images=False)

        with (
            patch("app.pipeline.stage6_store._precompute_embeddings", new=AsyncMock(return_value=([], "bge-m3"))),
            patch("app.pipeline.stage6_store._save_document", new=AsyncMock()),
            patch("app.pipeline.stage6_store._save_chunks", new=AsyncMock()),
            patch("app.pipeline.stage6_store._insert_embedding_rows", new=AsyncMock()),
            patch("app.pipeline.stage6_store._save_to_neo4j", new=AsyncMock(return_value=True)),
            patch("app.pipeline.stage6_store._save_page_images", new=AsyncMock(return_value=[])),
            patch("aiofiles.open"),
        ):
            result = await stage6_store(state, factory, storage)

        assert result["storage_paths"]["page_images"] == []
