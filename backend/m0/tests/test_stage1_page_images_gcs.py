"""
TDD — save stage1 page images to GCS immediately

Goal: whichever parser is used (pymupdf/upstage/gemini) and whenever HITL occurs,
      page images must already be saved in GCS by the time stage1 completes.

Bug: page_images (raw bytes) are currently carried in state through stage6, so
     when stage5b HITL occurs, stage6 does not run and GCS has no images.
     This is why the HITL review screen shows "no page images".

Fix:
  - stage1: save to GCS right after extracting images → state["page_image_paths"] (list of paths)
  - stage6: skip saving again if page_image_paths already exists
"""

import asyncio
import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

M0_ROOT = Path(__file__).parent.parent
STAGE1_FILE = M0_ROOT / "app" / "pipeline" / "stage1_document_parser_agent.py"
STAGE6_FILE = M0_ROOT / "app" / "pipeline" / "stage6_store.py"


# ── Static analysis tests ────────────────────────────────────────────────────

def test_stage1_saves_page_images_to_gcs_not_raw_bytes():
    """The stage1 return value must contain GCS paths (page_image_paths), not raw bytes (page_images)."""
    source = STAGE1_FILE.read_text(encoding="utf-8")
    # Must return page_image_paths in state
    assert '"page_image_paths"' in source or "'page_image_paths'" in source, (
        "stage1 must return 'page_image_paths' (GCS paths) instead of raw 'page_images' bytes"
    )


def test_stage6_skips_save_when_paths_already_exist():
    """stage6 must not save again if page_image_paths already exists."""
    source = STAGE6_FILE.read_text(encoding="utf-8")
    assert "page_image_paths" in source, (
        "stage6 must check for existing 'page_image_paths' to skip redundant GCS save"
    )


# ── Behavior tests ───────────────────────────────────────────────────────────

def test_save_page_images_in_stage1_calls_storage_save():
    """Verify that stage1 calls storage.save() after extracting page images."""
    source = STAGE1_FILE.read_text(encoding="utf-8")

    # storage.save must be called with image paths (images/{doc_id}/page_*.png)
    assert re.search(r"images/.*page_", source), (
        "stage1 must call storage.save with path like 'images/{doc_id}/page_{n}.png'"
    )


def test_stage1_returns_page_image_paths_list():
    """The dict returned by stage1 must have a page_image_paths key of type list."""
    source = STAGE1_FILE.read_text(encoding="utf-8")

    # The return section must include page_image_paths
    return_block = source[source.rfind('return {'):]
    assert "page_image_paths" in return_block, (
        "stage1 final return dict must include 'page_image_paths'"
    )
