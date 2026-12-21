"""
TDD — delete derived GCS files on HITL reject

Policy:
  DELETE  images/{doc_id}/page_*.png   (page images — large)
  DELETE  markdown/{doc_id}/*          (derived markdown)
  KEEP    originals/{doc_id}.*         (original — may be reprocessed)
  KEEP    documents record              (audit history)
"""

import re
from pathlib import Path

M0_ROOT         = Path(__file__).parent.parent
STORAGE_FILE    = M0_ROOT / "app" / "storage.py"
HITL_ROUTE_FILE = M0_ROOT / "app" / "routes" / "hitl_routes.py"


# ── Storage interface ─────────────────────────────────────────────────────────

def test_storage_has_delete_method():
    """The Storage ABC must have a delete(path) method."""
    source = STORAGE_FILE.read_text(encoding="utf-8")
    assert re.search(r"async def delete\s*\(", source), (
        "Storage must define 'async def delete(self, path)'"
    )


def test_storage_has_list_prefix_method():
    """The Storage ABC must have a list_prefix(prefix) method."""
    source = STORAGE_FILE.read_text(encoding="utf-8")
    assert re.search(r"async def list_prefix\s*\(", source), (
        "Storage must define 'async def list_prefix(self, prefix)'"
    )


# ── reject endpoint behavior ──────────────────────────────────────────────────

def test_reject_calls_delete_images():
    """reject_hitl must delete the images/{doc_id}/ path."""
    source = HITL_ROUTE_FILE.read_text(encoding="utf-8")
    assert re.search(r"images/.*doc_id", source), (
        "reject_hitl must delete 'images/{doc_id}/' page images from storage"
    )


def test_reject_calls_delete_markdown():
    """reject_hitl must delete the markdown/{doc_id}/ path."""
    source = HITL_ROUTE_FILE.read_text(encoding="utf-8")
    assert re.search(r"markdown/.*doc_id", source), (
        "reject_hitl must delete 'markdown/{doc_id}/' files from storage"
    )


def test_reject_does_not_delete_originals():
    """reject_hitl must not use the originals/ path as a prefix to delete."""
    source = HITL_ROUTE_FILE.read_text(encoding="utf-8")
    reject_fn = _extract_reject_function(source)
    # The actual prefix list must not include originals/
    # (mentions in docstrings/comments are allowed)
    assert not re.search(r'["\']originals/.*?["\']', reject_fn), (
        "reject_hitl must NOT include 'originals/' in deletion prefix list"
    )


def test_reject_uses_list_prefix_then_delete():
    """reject_hitl must list files with list_prefix and then delete them."""
    source = HITL_ROUTE_FILE.read_text(encoding="utf-8")
    assert "list_prefix" in source, (
        "reject_hitl must use list_prefix() to enumerate files before deleting"
    )
    assert re.search(r"\.delete\(", source), (
        "reject_hitl must call storage.delete() to remove files"
    )


def _extract_reject_function(source: str) -> str:
    """Extract only the body of the reject_hitl function."""
    start = source.find("async def reject_hitl")
    if start == -1:
        return source
    # Up to the next @router or async def
    next_fn = re.search(r"\n@router|\nasync def ", source[start + 1:])
    end = start + 1 + next_fn.start() if next_fn else len(source)
    return source[start:end]
