"""TDD (RED): SearchResultItem + ChatSource — verify the page_image_path field.

Under test:
    kms_routes.SearchResultItem  → page_image_path: Optional[str] field
    chat_routes.ChatSource       → page_image_path: Optional[str] field

User Journey:
    As a frontend consuming the KMS search API, I want each search result to include
    page_image_path so that I can render the original document page image
    alongside the matched text chunk for multimodal context.

ALL TESTS SHOULD FAIL UNTIL page_image_path is added to SearchResultItem and ChatSource.
"""

from __future__ import annotations


# ---------------------------------------------------------------------------
# User Journey 1: SearchResultItem — page_image_path field
# ---------------------------------------------------------------------------

class TestSearchResultItemSchema:

    def test_has_page_image_path_field(self):
        """SearchResultItem must have a page_image_path field."""
        from app.routes.kms_routes import SearchResultItem

        fields = SearchResultItem.model_fields
        assert "page_image_path" in fields, (
            "SearchResultItem has no page_image_path field. "
            "Add page_image_path: str | None = None to SearchResultItem in kms_routes.py."
        )

    def test_page_image_path_is_optional(self):
        """page_image_path must be Optional (default None)."""
        from app.routes.kms_routes import SearchResultItem

        # An instance can be created without page_image_path
        item = SearchResultItem(
            chunk_id="abc",
            content="내용",
            score=0.9,
        )
        assert item.page_image_path is None

    def test_page_image_path_accepts_string(self):
        """page_image_path must accept a string path."""
        from app.routes.kms_routes import SearchResultItem

        path = "images/doc-id/page_1.png"
        item = SearchResultItem(
            chunk_id="abc",
            content="내용",
            score=0.9,
            page_image_path=path,
        )
        assert item.page_image_path == path

    def test_page_image_path_serialized_in_json(self):
        """The JSON serialization must include page_image_path."""
        from app.routes.kms_routes import SearchResultItem

        item = SearchResultItem(
            chunk_id="abc",
            content="내용",
            score=0.9,
            page_image_path="images/doc-id/page_2.png",
        )
        data = item.model_dump()
        assert "page_image_path" in data
        assert data["page_image_path"] == "images/doc-id/page_2.png"

    def test_page_image_path_none_serialized_in_json(self):
        """page_image_path=None must also be included in the JSON."""
        from app.routes.kms_routes import SearchResultItem

        item = SearchResultItem(chunk_id="abc", content="내용", score=0.5)
        data = item.model_dump()
        assert "page_image_path" in data
        assert data["page_image_path"] is None


# ---------------------------------------------------------------------------
# User Journey 2: ChatSource — page_image_path field
# ---------------------------------------------------------------------------

class TestChatSourceSchema:

    def test_has_page_image_path_field(self):
        """ChatSource must have a page_image_path field."""
        from app.routes.chat_routes import ChatSource

        fields = ChatSource.model_fields
        assert "page_image_path" in fields, (
            "ChatSource has no page_image_path field. "
            "Add page_image_path: str | None = None to ChatSource in chat_routes.py."
        )

    def test_page_image_path_is_optional(self):
        """page_image_path must be Optional (default None)."""
        from app.routes.chat_routes import ChatSource

        source = ChatSource(chunk_id="abc", content="내용", score=0.8)
        assert source.page_image_path is None

    def test_page_image_path_accepts_string(self):
        """page_image_path must accept a string path."""
        from app.routes.chat_routes import ChatSource

        path = "images/doc-id/page_3.png"
        source = ChatSource(
            chunk_id="abc",
            content="내용",
            score=0.8,
            page_image_path=path,
        )
        assert source.page_image_path == path

    def test_page_image_path_serialized_in_json(self):
        """The JSON serialization must include page_image_path."""
        from app.routes.chat_routes import ChatSource

        source = ChatSource(
            chunk_id="abc",
            content="내용",
            score=0.8,
            page_image_path="images/doc-id/page_3.png",
        )
        data = source.model_dump()
        assert "page_image_path" in data
        assert data["page_image_path"] == "images/doc-id/page_3.png"
