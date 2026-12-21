"""
TDD tests for run_pipeline.py

RED: run_pipeline.py does not exist, so the import fails → everything fails
GREEN: passes after implementing run_pipeline.py
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

EVAL_DIR = Path(__file__).parent


# ---------------------------------------------------------------------------
# Test 1: load golden_dataset
# ---------------------------------------------------------------------------

def test_load_eval_docs_returns_only_files_that_exist():
    """Return only golden_dataset documents whose file actually exists."""
    from tests.eval.run_pipeline import load_eval_docs

    docs = load_eval_docs()
    assert len(docs) > 0
    for doc in docs:
        assert "id" in doc
        assert "file" in doc
        assert "file_type" in doc
        file_path = EVAL_DIR / doc["file"]
        assert file_path.exists(), f"File not found: {file_path}"


# ---------------------------------------------------------------------------
# Test 2: upload a document → return doc_id
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_upload_document_returns_doc_id():
    """Calling POST /kms/upload returns a doc_id."""
    from tests.eval.run_pipeline import upload_document

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "doc_id": "test-doc-id-001",
        "status": "processing",
        "message": "파이프라인 시작",
    }

    with patch("httpx.AsyncClient.post", return_value=mock_response):
        doc_id = await upload_document(
            base_url="http://localhost:8000",
            file_path=EVAL_DIR / "documents/md/md_01_tech_intro.md",
        )

    assert doc_id == "test-doc-id-001"


# ---------------------------------------------------------------------------
# Test 3: status polling → completes as stored
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_poll_status_returns_stored():
    """Stops when GET /kms/status/{doc_id} returns stored."""
    from tests.eval.run_pipeline import poll_until_done

    responses = [
        {"status": "processing", "quality_score": None},
        {"status": "processing", "quality_score": None},
        {"status": "stored",     "quality_score": 0.92},
    ]
    call_count = 0

    async def mock_get(*args, **kwargs):
        nonlocal call_count
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = responses[min(call_count, len(responses) - 1)]
        call_count += 1
        return resp

    with patch("httpx.AsyncClient.get", side_effect=mock_get):
        result = await poll_until_done(
            base_url="http://localhost:8000",
            doc_id="test-doc-id-001",
            poll_interval=0,
            max_retries=5,
        )

    assert result["status"] == "stored"
    assert result["quality_score"] == 0.92


# ---------------------------------------------------------------------------
# Test 4: status polling → hitl_pending also counts as complete
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_poll_status_accepts_hitl_pending():
    """The hitl_pending status also counts as complete."""
    from tests.eval.run_pipeline import poll_until_done

    async def mock_get(*args, **kwargs):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"status": "hitl_pending", "quality_score": 0.65}
        return resp

    with patch("httpx.AsyncClient.get", side_effect=mock_get):
        result = await poll_until_done(
            base_url="http://localhost:8000",
            doc_id="test-doc-id-001",
            poll_interval=0,
            max_retries=5,
        )

    assert result["status"] == "hitl_pending"


# ---------------------------------------------------------------------------
# Test 5: polling timeout
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_poll_status_timeout_raises():
    """Raises TimeoutError when max_retries is exceeded."""
    from tests.eval.run_pipeline import poll_until_done

    async def mock_get(*args, **kwargs):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"status": "processing", "quality_score": None}
        return resp

    with patch("httpx.AsyncClient.get", side_effect=mock_get):
        with pytest.raises(TimeoutError):
            await poll_until_done(
                base_url="http://localhost:8000",
                doc_id="test-doc-id-001",
                poll_interval=0,
                max_retries=3,
            )


# ---------------------------------------------------------------------------
# Test 6: collect metadata
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_fetch_metadata_returns_title_category_tags():
    """Returns title/category/tags from GET /kms/docs/{doc_id}/metadata."""
    from tests.eval.run_pipeline import fetch_metadata

    async def mock_get(*args, **kwargs):
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "doc_id": "test-doc-id-001",
            "title": "대규모 언어 모델(LLM) 기술 개요",
            "category": "AI_ML",
            "tags": ["LLM", "트랜스포머"],
            "source": "upload",
            "file_type": "md",
        }
        return resp

    with patch("httpx.AsyncClient.get", side_effect=mock_get):
        meta = await fetch_metadata(
            base_url="http://localhost:8000",
            doc_id="test-doc-id-001",
        )

    assert meta["title"] == "대규모 언어 모델(LLM) 기술 개요"
    assert meta["category"] == "AI_ML"
    assert "LLM" in meta["tags"]


# ---------------------------------------------------------------------------
# Test 6b: fetch_metadata → child_chunk_count (P0 TDD)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_fetch_metadata_returns_child_chunk_count():
    """Returns the number of child-type entries in the /details chunks list as child_chunk_count."""
    from tests.eval.run_pipeline import fetch_metadata

    async def mock_get(*args, **kwargs):
        url = args[0] if args else ""
        resp = MagicMock()
        resp.status_code = 200
        if "/metadata" in url:
            resp.json.return_value = {
                "doc_id": "test-doc-id-001",
                "title": "테스트 문서",
                "category": "AI_ML",
                "tags": [],
                "source": "upload",
                "file_type": "md",
            }
        elif "/entities" in url:
            resp.json.return_value = {"entities": []}
        elif "/details" in url:
            resp.json.return_value = {
                "quality_score": 0.9,
                "chunks": [
                    {"chunk_type": "parent"},
                    {"chunk_type": "child"},
                    {"chunk_type": "child"},
                    {"chunk_type": "child"},
                ],
            }
        else:
            resp.json.return_value = {}
        return resp

    with patch("httpx.AsyncClient.get", side_effect=mock_get):
        meta = await fetch_metadata(
            base_url="http://localhost:8000",
            doc_id="test-doc-id-001",
        )

    assert "child_chunk_count" in meta, (
        "fetch_metadata() does not return the 'child_chunk_count' key — run_pipeline.py needs a fix"
    )
    assert meta["child_chunk_count"] == 3, (
        f"child chunk count mismatch: expected=3, actual={meta.get('child_chunk_count')}"
    )


@pytest.mark.asyncio
async def test_fetch_metadata_child_chunk_count_none_when_details_fails():
    """child_chunk_count must be None when /details fails."""
    from tests.eval.run_pipeline import fetch_metadata

    async def mock_get(*args, **kwargs):
        url = args[0] if args else ""
        resp = MagicMock()
        if "/metadata" in url:
            resp.status_code = 200
            resp.json.return_value = {"title": "T", "category": "C", "tags": []}
        elif "/entities" in url:
            resp.status_code = 200
            resp.json.return_value = {"entities": []}
        else:
            resp.status_code = 500
        return resp

    with patch("httpx.AsyncClient.get", side_effect=mock_get):
        meta = await fetch_metadata(
            base_url="http://localhost:8000",
            doc_id="test-doc-id-001",
        )

    assert meta.get("child_chunk_count") is None, (
        f"child_chunk_count must be None when details fails. Actual: {meta.get('child_chunk_count')}"
    )


# ---------------------------------------------------------------------------
# Test 6c: build_output_entry → child_chunk_count (P0 TDD)
# ---------------------------------------------------------------------------

def test_build_output_entry_includes_child_chunk_count():
    """build_output_entry() must include child_chunk_count in the output."""
    from tests.eval.run_pipeline import build_output_entry

    entry = build_output_entry(
        golden_id="md_01",
        doc_id="uuid-001",
        file_type="md",
        title="테스트",
        category="AI_ML",
        tags=[],
        entities={},
        quality_score=0.9,
        status="stored",
        child_chunk_count=5,
    )

    assert "child_chunk_count" in entry, (
        "no 'child_chunk_count' key in the build_output_entry() return value — run_pipeline.py needs a fix"
    )
    assert entry["child_chunk_count"] == 5


# ---------------------------------------------------------------------------
# Test 7: verify the pipeline_output.json format
# ---------------------------------------------------------------------------

def test_build_output_entry_has_required_fields():
    """Check that pipeline_output.json entries are in a format run_eval.py can read."""
    from tests.eval.run_pipeline import build_output_entry

    entry = build_output_entry(
        golden_id="md_01",
        doc_id="uuid-001",
        file_type="md",
        title="테스트 제목",
        category="AI_ML",
        tags=["LLM", "GPT"],
        entities={},
        quality_score=0.9,
        status="stored",
    )

    assert entry["golden_id"] == "md_01"
    assert entry["doc_id"] == "uuid-001"
    assert entry["title"] == "테스트 제목"
    assert entry["category"] == "AI_ML"
    assert entry["tags"] == ["LLM", "GPT"]
    assert entry["entities"] == {}
    assert entry["quality_score"] == 0.9
    assert entry["status"] == "stored"


# ---------------------------------------------------------------------------
# T1: fetch_metadata → parsing_time_ms, parser_used (Stage 1 performance)
# ---------------------------------------------------------------------------

def _make_url_aware_mock(details_extra: dict | None = None):
    """Mock GET function that returns a different response per URL pattern."""
    async def mock_get(*args, **kwargs):
        url = args[0] if args else ""
        resp = MagicMock()
        resp.status_code = 200
        if "/metadata" in url:
            resp.json.return_value = {
                "doc_id": "test-id",
                "title": "테스트", "category": "AI_ML", "tags": [], "source": "upload",
            }
        elif "/entities" in url:
            resp.json.return_value = {"entities": []}
        elif "/details" in url:
            details = {
                "quality_score": 0.9,
                "chunks": [{"chunk_type": "child"}],
                "parsing_time_ms": 5200,
                "parser_used": "pymupdf",
                "stage5_latency_ms": 8100,
            }
            if details_extra:
                details.update(details_extra)
            resp.json.return_value = details
        else:
            resp.json.return_value = {}
        return resp
    return mock_get


@pytest.mark.asyncio
async def test_fetch_metadata_returns_parsing_time_ms():
    """Must collect parsing_time_ms from the /details response (T1)."""
    from tests.eval.run_pipeline import fetch_metadata

    with patch("httpx.AsyncClient.get", side_effect=_make_url_aware_mock()):
        meta = await fetch_metadata(base_url="http://localhost:8000", doc_id="test-id")

    assert "parsing_time_ms" in meta, (
        f"no parsing_time_ms in fetch_metadata(). Keys: {sorted(meta.keys())}"
    )
    assert meta["parsing_time_ms"] == 5200


@pytest.mark.asyncio
async def test_fetch_metadata_returns_parser_used():
    """Must collect parser_used from the /details response (T1)."""
    from tests.eval.run_pipeline import fetch_metadata

    with patch("httpx.AsyncClient.get", side_effect=_make_url_aware_mock()):
        meta = await fetch_metadata(base_url="http://localhost:8000", doc_id="test-id")

    assert "parser_used" in meta, (
        f"no parser_used in fetch_metadata(). Keys: {sorted(meta.keys())}"
    )
    assert meta["parser_used"] == "pymupdf"


# ---------------------------------------------------------------------------
# T5: fetch_metadata → stage5_latency_ms (Stage 5 LLM latency)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_fetch_metadata_returns_stage5_latency_ms():
    """Must collect stage5_latency_ms from the /details response (T5)."""
    from tests.eval.run_pipeline import fetch_metadata

    with patch("httpx.AsyncClient.get", side_effect=_make_url_aware_mock()):
        meta = await fetch_metadata(base_url="http://localhost:8000", doc_id="test-id")

    assert "stage5_latency_ms" in meta, (
        f"no stage5_latency_ms in fetch_metadata(). Keys: {sorted(meta.keys())}"
    )
    assert meta["stage5_latency_ms"] == 8100


@pytest.mark.asyncio
async def test_fetch_metadata_stage5_latency_ms_none_when_absent():
    """Must return None when /details has no stage5_latency_ms."""
    from tests.eval.run_pipeline import fetch_metadata

    with patch("httpx.AsyncClient.get", side_effect=_make_url_aware_mock({"stage5_latency_ms": None})):
        meta = await fetch_metadata(base_url="http://localhost:8000", doc_id="test-id")

    assert meta.get("stage5_latency_ms") is None


# ---------------------------------------------------------------------------
# T1: build_output_entry → parsing_time_ms, parser_used
# ---------------------------------------------------------------------------

def test_build_output_entry_includes_parsing_time_ms():
    """build_output_entry() must include parsing_time_ms in the output (T1)."""
    from tests.eval.run_pipeline import build_output_entry

    entry = build_output_entry(
        golden_id="md_01", doc_id="test-id", file_type="md",
        title="테스트", category="AI_ML", tags=[], entities={},
        quality_score=0.9, status="stored",
        parsing_time_ms=5200,
    )

    assert "parsing_time_ms" in entry
    assert entry["parsing_time_ms"] == 5200


def test_build_output_entry_includes_parser_used():
    """build_output_entry() must include parser_used in the output (T1)."""
    from tests.eval.run_pipeline import build_output_entry

    entry = build_output_entry(
        golden_id="md_01", doc_id="test-id", file_type="md",
        title="테스트", category="AI_ML", tags=[], entities={},
        quality_score=0.9, status="stored",
        parser_used="gemini",
    )

    assert "parser_used" in entry
    assert entry["parser_used"] == "gemini"


# ---------------------------------------------------------------------------
# T3: fetch_metadata → chunk distribution
#     parent_chunk_count, avg_child_per_parent, avg_chunk_tokens
# ---------------------------------------------------------------------------

def _make_chunk_dist_mock(chunks: list[dict]):
    """URL-aware mock for T3: injects the desired chunks array into /details."""
    async def mock_get(*args, **kwargs):
        url = args[0] if args else ""
        resp = MagicMock()
        resp.status_code = 200
        if "/metadata" in url:
            resp.json.return_value = {
                "doc_id": "test-id",
                "title": "테스트", "category": "AI_ML", "tags": [], "source": "upload",
            }
        elif "/entities" in url:
            resp.json.return_value = {"entities": []}
        elif "/details" in url:
            resp.json.return_value = {"quality_score": 0.9, "chunks": chunks}
        else:
            resp.json.return_value = {}
        return resp
    return mock_get


@pytest.mark.asyncio
async def test_fetch_metadata_returns_parent_chunk_count():
    """Must return the number of parent-type /details chunks as parent_chunk_count (T3)."""
    from tests.eval.run_pipeline import fetch_metadata

    chunks = [
        {"chunk_type": "parent", "token_count": 200},
        {"chunk_type": "child",  "token_count": 80},
        {"chunk_type": "child",  "token_count": 90},
        {"chunk_type": "parent", "token_count": 180},
        {"chunk_type": "child",  "token_count": 70},
    ]

    with patch("httpx.AsyncClient.get", side_effect=_make_chunk_dist_mock(chunks)):
        meta = await fetch_metadata(base_url="http://localhost:8000", doc_id="test-id")

    assert "parent_chunk_count" in meta, (
        f"no parent_chunk_count. Keys: {sorted(meta.keys())}"
    )
    assert meta["parent_chunk_count"] == 2


@pytest.mark.asyncio
async def test_fetch_metadata_returns_avg_child_per_parent():
    """avg_child_per_parent = child_count / parent_count (T3)."""
    from tests.eval.run_pipeline import fetch_metadata

    # 2 parents, 5 children → 5/2 = 2.5
    chunks = [
        {"chunk_type": "parent", "token_count": 200},
        {"chunk_type": "child",  "token_count": 80},
        {"chunk_type": "child",  "token_count": 90},
        {"chunk_type": "child",  "token_count": 75},
        {"chunk_type": "parent", "token_count": 180},
        {"chunk_type": "child",  "token_count": 70},
        {"chunk_type": "child",  "token_count": 85},
    ]

    with patch("httpx.AsyncClient.get", side_effect=_make_chunk_dist_mock(chunks)):
        meta = await fetch_metadata(base_url="http://localhost:8000", doc_id="test-id")

    assert "avg_child_per_parent" in meta, (
        f"no avg_child_per_parent. Keys: {sorted(meta.keys())}"
    )
    assert meta["avg_child_per_parent"] == pytest.approx(2.5, abs=0.01)


@pytest.mark.asyncio
async def test_fetch_metadata_returns_avg_chunk_tokens():
    """avg_chunk_tokens = sum(token_count) / total_chunks (T3)."""
    from tests.eval.run_pipeline import fetch_metadata

    # (200 + 100 + 100) / 3 = 133.33
    chunks = [
        {"chunk_type": "parent", "token_count": 200},
        {"chunk_type": "child",  "token_count": 100},
        {"chunk_type": "child",  "token_count": 100},
    ]

    with patch("httpx.AsyncClient.get", side_effect=_make_chunk_dist_mock(chunks)):
        meta = await fetch_metadata(base_url="http://localhost:8000", doc_id="test-id")

    assert "avg_chunk_tokens" in meta, (
        f"no avg_chunk_tokens. Keys: {sorted(meta.keys())}"
    )
    assert meta["avg_chunk_tokens"] == pytest.approx(133.33, abs=0.01)


@pytest.mark.asyncio
async def test_fetch_metadata_avg_child_per_parent_none_when_no_parents():
    """Without parent chunks, avg_child_per_parent must be None (prevents zero-division)."""
    from tests.eval.run_pipeline import fetch_metadata

    chunks = [{"chunk_type": "child", "token_count": 80}]

    with patch("httpx.AsyncClient.get", side_effect=_make_chunk_dist_mock(chunks)):
        meta = await fetch_metadata(base_url="http://localhost:8000", doc_id="test-id")

    assert meta.get("avg_child_per_parent") is None, (
        f"avg_child_per_parent is not None when there is no parent: {meta.get('avg_child_per_parent')}"
    )


@pytest.mark.asyncio
async def test_fetch_metadata_chunk_stats_none_when_chunks_empty():
    """If the chunks array is empty, all distribution metrics must be None."""
    from tests.eval.run_pipeline import fetch_metadata

    with patch("httpx.AsyncClient.get", side_effect=_make_chunk_dist_mock([])):
        meta = await fetch_metadata(base_url="http://localhost:8000", doc_id="test-id")

    assert meta.get("parent_chunk_count") is None
    assert meta.get("avg_child_per_parent") is None
    assert meta.get("avg_chunk_tokens") is None


def test_build_output_entry_includes_chunk_distribution():
    """build_output_entry() must include the T3 chunk distribution metrics."""
    from tests.eval.run_pipeline import build_output_entry

    entry = build_output_entry(
        golden_id="md_01", doc_id="test-id", file_type="md",
        title="테스트", category="AI_ML", tags=[], entities={},
        quality_score=0.9, status="stored",
        parent_chunk_count=3,
        avg_child_per_parent=4.0,
        avg_chunk_tokens=120.5,
    )

    assert entry.get("parent_chunk_count") == 3
    assert entry.get("avg_child_per_parent") == 4.0
    assert entry.get("avg_chunk_tokens") == 120.5
