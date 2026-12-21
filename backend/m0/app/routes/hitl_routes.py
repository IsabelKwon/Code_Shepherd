"""
HITL (Human-in-the-Loop) queue management API — SQLAlchemy async version

Endpoints:
    GET  /hitl/queue                              List pending HITL items
    GET  /hitl/queue/{queue_id}                   Details of one item
    POST /hitl/queue/{queue_id}/approve           Approve (optional automatic reprocessing)
    POST /hitl/queue/{queue_id}/reject            Reject
    POST /hitl/queue/{queue_id}/reprocess         Reprocess (corrected Markdown can be injected)
    GET  /hitl/queue/{queue_id}/markdown          Return the converted Markdown
    GET  /hitl/queue/{queue_id}/page-images       List parsed page images
    GET  /hitl/queue/{queue_id}/page/{page_num}   Return the image bytes of one page
    GET  /hitl/queue/{queue_id}/suggest-category  AI category suggestion
    POST /hitl/queue/{queue_id}/apply-category    KB Evolution: add category + reprocess
"""

from __future__ import annotations

import json
import logging
import os
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from shared.harness import AgentHarness
from shared.trace import DocPipelineStage, new_pipeline_trace
from app.storage import Storage, get_storage

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/hitl", tags=["HITL"])

# Injected in the main.py lifespan
_db_session_factory: async_sessionmaker[AsyncSession] | None = None
_storage: Storage | None = None

ALLOWED_ROLES = {"senior", "admin"}


def _require_reviewer(x_reviewer_role: str | None) -> None:
    """Verify that the X-Reviewer-Role header is senior or admin."""
    if not x_reviewer_role or x_reviewer_role.lower() not in ALLOWED_ROLES:
        raise HTTPException(
            status_code=403,
            detail="Only senior/admin roles may perform HITL actions. Header: X-Reviewer-Role",
        )


def _get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _db_session_factory is None:
        raise RuntimeError("The DB session factory is not initialized. Check the lifespan.")
    return _db_session_factory


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class HitlQueueItem(BaseModel):
    queue_id: str
    doc_id: str
    stage: str
    reason: str
    quality_score: float | None = None
    issues: dict | list | None = None
    status: str
    reviewer_id: str | None = None
    review_note: str | None = None
    created_at: str
    original_filename: str | None = None
    file_type: str | None = None
    parser_used: str | None = None


class HitlQueuePageResponse(BaseModel):
    items: list[HitlQueueItem]
    total: int
    limit: int
    offset: int


class ApproveRequest(BaseModel):
    reviewer_id: str
    review_note: str | None = None
    auto_reprocess: bool = False


class RejectRequest(BaseModel):
    reviewer_id: str
    review_note: str


class ReprocessRequest(BaseModel):
    reviewer_id: str
    corrected_markdown: str | None = None
    skip_validation: bool = False


class ApplyCategoryRequest(BaseModel):
    category: str
    description: str = ""
    reviewer_id: str = "admin"


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("/queue", response_model=HitlQueuePageResponse)
async def list_hitl_queue(
    status: str = "pending",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> HitlQueuePageResponse:
    """List the HITL queue (supports pagination)."""
    session_factory = _get_session_factory()
    async with session_factory() as session:
        count_result = await session.execute(
            text("SELECT COUNT(*) AS total FROM hitl_queue WHERE status = :status"),
            {"status": status},
        )
        count_row = count_result.mappings().fetchone()

        rows_result = await session.execute(
            text("""
                SELECT hq.queue_id::text, hq.doc_id::text, hq.stage, hq.reason,
                       hq.quality_score, hq.issues, hq.status, hq.reviewer_id,
                       hq.review_note, hq.created_at::text,
                       d.original_filename, d.file_type, d.parser_used
                FROM hitl_queue hq
                LEFT JOIN documents d USING (doc_id)
                WHERE hq.status = :status
                ORDER BY hq.created_at DESC
                LIMIT :limit OFFSET :offset
            """),
            {"status": status, "limit": limit, "offset": offset},
        )
        rows = rows_result.mappings().fetchall()

    total = count_row["total"] if count_row else 0
    return HitlQueuePageResponse(
        items=[_row_to_item(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/queue/{queue_id}", response_model=HitlQueueItem)
async def get_hitl_item(queue_id: str) -> HitlQueueItem:
    """Get the details of one HITL item."""
    session_factory = _get_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            text("""
                SELECT hq.queue_id::text, hq.doc_id::text, hq.stage, hq.reason,
                       hq.quality_score, hq.issues, hq.status, hq.reviewer_id,
                       hq.review_note, hq.created_at::text,
                       d.original_filename, d.file_type, d.parser_used
                FROM hitl_queue hq
                LEFT JOIN documents d USING (doc_id)
                WHERE hq.queue_id = :queue_id
            """),
            {"queue_id": str(UUID(queue_id))},
        )
        row = result.mappings().fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"HITL item not found: {queue_id}")
    return _row_to_item(row)


@router.post("/queue/{queue_id}/approve")
async def approve_hitl(
    queue_id: str,
    body: ApproveRequest,
    background_tasks: BackgroundTasks,
    x_reviewer_role: str | None = Header(default=None),
) -> dict:
    """
    Approve a HITL item.
    If auto_reprocess=True, reprocess in the background from stage3 with the saved Markdown.
    """
    _require_reviewer(x_reviewer_role)
    session_factory = _get_session_factory()

    async with session_factory() as session:
        pending_result = await session.execute(
            text("SELECT * FROM hitl_queue WHERE queue_id = :queue_id AND status = 'pending'"),
            {"queue_id": str(UUID(queue_id))},
        )
        row = pending_result.mappings().fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="No pending HITL item")

        await session.execute(
            text("""
                UPDATE hitl_queue
                SET status = 'approved', reviewer_id = :reviewer_id,
                    review_note = :review_note, reviewed_at = NOW()
                WHERE queue_id = :queue_id
            """),
            {
                "reviewer_id": body.reviewer_id,
                "review_note": body.review_note,
                "queue_id": str(UUID(queue_id)),
            },
        )
        await session.execute(
            text("UPDATE documents SET upload_status = 'approved' WHERE doc_id = :doc_id"),
            {"doc_id": str(row["doc_id"])},
        )
        await session.commit()

    if body.auto_reprocess:
        raw_issues = row["issues"] or {}
        issues = json.loads(raw_issues) if isinstance(raw_issues, str) else raw_issues
        background_tasks.add_task(
            _reprocess_document,
            doc_id=str(row["doc_id"]),
            stage=row["stage"],
            issues=issues,
        )
        return {
            "status": "approved",
            "message": "승인됨. 파이프라인 재처리를 백그라운드에서 시작합니다.",
        }

    return {
        "status": "approved",
        "message": "승인됨. 재처리하려면 /reprocess 엔드포인트를 호출하세요.",
    }


@router.post("/queue/{queue_id}/reject")
async def reject_hitl(
    queue_id: str,
    body: RejectRequest,
    x_reviewer_role: str | None = Header(default=None),
) -> dict:
    """Reject a HITL item. The document status changes to 'rejected' and derived GCS files are deleted.

    Deleted: images/{doc_id}/, markdown/{doc_id}/
    Kept: originals/{doc_id}.* (may be reprocessed), documents record (audit history)
    """
    _require_reviewer(x_reviewer_role)
    session_factory = _get_session_factory()

    async with session_factory() as session:
        pending_result = await session.execute(
            text("SELECT doc_id FROM hitl_queue WHERE queue_id = :queue_id AND status = 'pending'"),
            {"queue_id": str(UUID(queue_id))},
        )
        row = pending_result.mappings().fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="No pending HITL item")

        doc_id = str(row["doc_id"])

        await session.execute(
            text("""
                UPDATE hitl_queue
                SET status = 'rejected', reviewer_id = :reviewer_id,
                    review_note = :review_note, reviewed_at = NOW()
                WHERE queue_id = :queue_id
            """),
            {
                "reviewer_id": body.reviewer_id,
                "review_note": body.review_note,
                "queue_id": str(UUID(queue_id)),
            },
        )
        await session.execute(
            text("UPDATE documents SET upload_status = 'rejected' WHERE doc_id = :doc_id"),
            {"doc_id": doc_id},
        )
        await session.commit()

    # Delete derived GCS files (except originals/)
    from app.storage import get_storage
    storage = get_storage()
    deleted = 0
    for prefix in (f"images/{doc_id}/", f"markdown/{doc_id}/"):
        try:
            paths = await storage.list_prefix(prefix)
            for path in paths:
                await storage.delete(path)
                deleted += 1
        except Exception as e:
            logger.warning(f"Failed to delete files on reject (ignored): {e}", extra={"doc_id": doc_id})

    logger.info(f"reject done — {deleted} derived files deleted", extra={"doc_id": doc_id})
    return {"status": "rejected", "message": "거부됨. 문서 처리가 중단되었습니다."}


@router.post("/queue/{queue_id}/reprocess", status_code=202)
async def reprocess_hitl(
    queue_id: str,
    body: ReprocessRequest,
    background_tasks: BackgroundTasks,
    x_reviewer_role: str | None = Header(default=None),
) -> dict:
    """
    Reprocess a HITL item.
    If corrected_markdown is provided, rerun from stage2 with that content.
    Otherwise rerun from stage3 with the saved Markdown.
    """
    _require_reviewer(x_reviewer_role)
    session_factory = _get_session_factory()

    async with session_factory() as session:
        result = await session.execute(
            text("SELECT * FROM hitl_queue WHERE queue_id = :queue_id"),
            {"queue_id": str(UUID(queue_id))},
        )
        row = result.mappings().fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="HITL item not found")

        await session.execute(
            text("""
                UPDATE hitl_queue
                SET status = 'reprocessing', reviewer_id = :reviewer_id, reviewed_at = NOW()
                WHERE queue_id = :queue_id
            """),
            {"reviewer_id": body.reviewer_id, "queue_id": str(UUID(queue_id))},
        )
        await session.commit()

    raw_issues = row["issues"] or {}
    issues = json.loads(raw_issues) if isinstance(raw_issues, str) else raw_issues
    background_tasks.add_task(
        _reprocess_document,
        doc_id=str(row["doc_id"]),
        stage=row["stage"],
        issues=issues,
        corrected_markdown=body.corrected_markdown,
        skip_validation=body.skip_validation,
    )

    return {
        "status": "reprocessing",
        "message": "재처리가 백그라운드에서 시작됩니다.",
        "doc_id": str(row["doc_id"]),
    }


# ---------------------------------------------------------------------------
# KB Evolution — category suggest / apply endpoints
# ---------------------------------------------------------------------------

@router.get("/queue/{queue_id}/markdown")
async def get_markdown_endpoint(queue_id: str) -> dict:
    """Get the converted Markdown content of a HITL item."""
    return await _get_hitl_markdown(queue_id)


@router.get("/queue/{queue_id}/page-images")
async def list_page_images(queue_id: str) -> list[dict]:
    """Return the list of parsed page images for a HITL item's document.

    Looks first for images/{doc_id}/page_*.png saved to GCS in stage1, and
    falls back to chunk_embeddings.metadata.page_image_path if there are none.
    HITL occurs after stage5b and before stage6 (store), so images saved in stage1
    can be served even while chunk_embeddings is empty.
    """
    session_factory = _get_session_factory()
    storage = _storage or get_storage()

    async with session_factory() as session:
        result = await session.execute(
            text("SELECT doc_id::text FROM hitl_queue WHERE queue_id = :queue_id"),
            {"queue_id": str(UUID(queue_id))},
        )
        row = result.mappings().fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="HITL item not found")

    doc_id = row["doc_id"]

    # 1st choice: look up images saved to GCS in stage1 directly
    paths: list[str] = []
    try:
        raw_paths = await storage.list_prefix(f"images/{doc_id}/")
        # Sort in page_N.png order (parse N as a number)
        def _page_num(p: str) -> int:
            import re
            m = re.search(r"page_(\d+)", p)
            return int(m.group(1)) if m else 0
        paths = sorted(raw_paths, key=_page_num)
    except Exception as e:
        logger.warning(f"storage.list_prefix failed — falling back to chunk_embeddings: {e}", extra={"doc_id": doc_id})

    # 2nd choice: chunk_embeddings.metadata fallback (when reached after stage6)
    if not paths:
        async with session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT DISTINCT ce.metadata->>'page_image_path' AS path
                    FROM chunk_embeddings ce
                    JOIN chunks c ON c.chunk_id = ce.chunk_id
                    WHERE c.doc_id::text = :doc_id
                      AND ce.metadata->>'page_image_path' IS NOT NULL
                    ORDER BY path
                """),
                {"doc_id": doc_id},
            )
            paths = [r["path"] for r in result.mappings().fetchall() if r["path"]]

    page_images = []
    for i, path in enumerate(paths, start=1):
        page_images.append({
            "page": i,
            "url": f"/hitl/queue/{queue_id}/page/{i}",
            "gcs_path": path,
        })
    return page_images


@router.get("/queue/{queue_id}/page/{page_num}")
async def get_page_image_bytes(queue_id: str, page_num: int) -> Response:
    """Return the image of one page as bytes."""
    storage = _storage or get_storage()
    session_factory = _get_session_factory()

    async with session_factory() as session:
        result = await session.execute(
            text("SELECT doc_id::text FROM hitl_queue WHERE queue_id = :queue_id"),
            {"queue_id": str(UUID(queue_id))},
        )
        row = result.mappings().fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="HITL item not found")

    doc_id = row["doc_id"]

    # 1st choice: look up the image saved to GCS in stage1 directly
    paths: list[str] = []
    try:
        import re
        raw_paths = await storage.list_prefix(f"images/{doc_id}/")
        def _page_num_key(p: str) -> int:
            m = re.search(r"page_(\d+)", p)
            return int(m.group(1)) if m else 0
        paths = sorted(raw_paths, key=_page_num_key)
    except Exception:
        pass

    # 2nd choice: chunk_embeddings fallback
    if not paths:
        async with session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT DISTINCT ce.metadata->>'page_image_path' AS path
                    FROM chunk_embeddings ce
                    JOIN chunks c ON c.chunk_id = ce.chunk_id
                    WHERE c.doc_id::text = :doc_id
                      AND ce.metadata->>'page_image_path' IS NOT NULL
                    ORDER BY path
                """),
                {"doc_id": doc_id},
            )
            paths = [r["path"] for r in result.mappings().fetchall() if r["path"]]

    if page_num < 1 or page_num > len(paths):
        raise HTTPException(status_code=404, detail=f"Page {page_num} not found ({len(paths)} pages in total)")

    gcs_path = paths[page_num - 1]
    try:
        img_bytes = await storage.load(gcs_path)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"Failed to load the image: {exc}") from exc

    media_type = "image/png"
    if gcs_path.lower().endswith((".jpg", ".jpeg")):
        media_type = "image/jpeg"
    return Response(content=img_bytes, media_type=media_type)


@router.get("/queue/{queue_id}/suggest-category")
async def suggest_category_endpoint(queue_id: str) -> dict:
    """KB Evolution — get the AI category suggestion."""
    return await _suggest_category_for_hitl(queue_id)


@router.post("/queue/{queue_id}/apply-category", status_code=202)
async def apply_category_endpoint(
    queue_id: str,
    body: ApplyCategoryRequest,
    background_tasks: BackgroundTasks,
    x_reviewer_role: str | None = Header(default=None),
) -> dict:
    """KB Evolution — add the category to the DB + restart the pipeline."""
    _require_reviewer(x_reviewer_role)
    background_tasks.add_task(
        _apply_category_from_hitl,
        queue_id=queue_id,
        category=body.category,
        description=body.description,
    )
    return {
        "status": "applying",
        "message": f"카테고리 '{body.category}' 추가 및 재처리를 시작합니다.",
    }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _row_to_item(row) -> HitlQueueItem:
    d = dict(row)
    issues = d.get("issues")
    if isinstance(issues, str):
        try:
            issues = json.loads(issues)
        except (json.JSONDecodeError, TypeError):
            issues = None
    d["issues"] = issues
    return HitlQueueItem(**d)


async def _get_hitl_markdown(queue_id: str) -> dict:
    """Return the converted Markdown content of a HITL item."""
    storage = _storage or get_storage()
    session_factory = _get_session_factory()

    async with session_factory() as session:
        result = await session.execute(
            text("""
                SELECT hq.issues, hq.doc_id::text, d.markdown_path AS doc_markdown_path
                FROM hitl_queue hq
                LEFT JOIN documents d USING (doc_id)
                WHERE hq.queue_id = :queue_id
            """),
            {"queue_id": str(UUID(queue_id))},
        )
        row = result.mappings().fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="HITL item not found")

    raw_issues = row["issues"] or {}
    issues = json.loads(raw_issues) if isinstance(raw_issues, str) else raw_issues
    doc_id = row["doc_id"]

    # Priority: issues.markdown_storage_path → documents.markdown_path → standard path fallback
    markdown_path = (
        (issues.get("markdown_storage_path") if isinstance(issues, dict) else None)
        or row.get("doc_markdown_path")
        or f"markdown/{doc_id}/raw.md"
    )

    try:
        raw = await storage.load(markdown_path)
        markdown = raw.decode("utf-8") if isinstance(raw, bytes) else raw
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"Failed to load the Markdown: {exc}") from exc

    return {"markdown": markdown, "path": markdown_path}


async def _suggest_category_for_hitl(queue_id: str) -> dict:
    """Return the category_reasoning / category_alternatives saved in hitl_queue.issues."""
    session_factory = _get_session_factory()
    async with session_factory() as session:
        result = await session.execute(
            text("SELECT issues FROM hitl_queue WHERE queue_id = :queue_id"),
            {"queue_id": str(UUID(queue_id))},
        )
        row = result.mappings().fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="HITL item not found")

    raw_issues = row["issues"] or {}
    issues_data = json.loads(raw_issues) if isinstance(raw_issues, str) else raw_issues

    reasoning = issues_data.get("category_reasoning", "")
    alternatives = issues_data.get("category_alternatives", [])
    proposed = _extract_proposed_category(issues_data.get("issues", []))

    suggested = ([proposed] if proposed else []) + [
        a for a in alternatives if a != proposed
    ]

    return {
        "suggested": suggested[:3],
        "reasoning": reasoning,
        "category_reasoning": reasoning,
        "alternatives": alternatives,
        "category_alternatives": alternatives,
    }


def _extract_proposed_category(issues: list[str]) -> str:
    """Extract the category name from the issues list using the '새 카테고리 제안: ...' pattern."""
    for issue in issues:
        if "새 카테고리 제안:" in issue:
            return issue.split("새 카테고리 제안:")[-1].strip().strip("'\"")
    return ""


async def _apply_category_from_hitl(
    queue_id: str,
    category: str,
    description: str = "",
) -> None:
    """Add the selected category to the DB and start reprocessing the pipeline."""
    from app.categories_db import add_category

    session_factory = _get_session_factory()

    # 1. Add to the categories table (ignored if already present)
    await add_category(session_factory, category, description)

    # 2. Look up the HITL item + update its status
    async with session_factory() as session:
        result = await session.execute(
            text("SELECT * FROM hitl_queue WHERE queue_id = :queue_id"),
            {"queue_id": str(UUID(queue_id))},
        )
        row = result.mappings().fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="HITL item not found")

        await session.execute(
            text("""
                UPDATE hitl_queue
                SET status = 'approved', reviewed_at = NOW()
                WHERE queue_id = :queue_id
            """),
            {"queue_id": str(UUID(queue_id))},
        )
        await session.commit()

    # 3. Reprocess the pipeline (applies the human-approved category)
    raw_issues = row["issues"] or {}
    issues = json.loads(raw_issues) if isinstance(raw_issues, str) else raw_issues

    await _reprocess_document(
        doc_id=str(row["doc_id"]),
        stage=row["stage"],
        issues=issues,
        corrected_category=category,
        skip_validation=True,
    )


async def _reprocess_document(
    doc_id: str,
    stage: str,
    issues: dict,
    corrected_markdown: str | None = None,
    skip_validation: bool = False,
    corrected_category: str | None = None,
) -> None:
    """
    Background reprocessing.
    - With corrected_markdown: stage2 (revalidate) → stage3 → stage4 → stage5 → stage6
    - Without it and skip_validation=True: stage3 → stage4 → stage5 → stage6
    """
    session_factory = _db_session_factory
    if session_factory is None:
        logger.error("DB session factory not initialized — reprocessing aborted", extra={"doc_id": doc_id})
        return
    storage = _storage or get_storage()

    # Update status at the start of reprocessing
    async with session_factory() as session:
        await session.execute(
            text("UPDATE documents SET upload_status = 'reprocessing' WHERE doc_id = :doc_id"),
            {"doc_id": doc_id},
        )
        await session.commit()

    # Look up the saved Markdown path
    markdown_path = issues.get("markdown_storage_path") if isinstance(issues, dict) else None

    if markdown_path is None:
        try:
            async with session_factory() as session:
                result = await session.execute(
                    text("SELECT markdown_path FROM documents WHERE doc_id = :doc_id"),
                    {"doc_id": doc_id},
                )
                doc_row = result.mappings().fetchone()
                if doc_row and doc_row["markdown_path"]:
                    markdown_path = doc_row["markdown_path"]
        except Exception as e:
            logger.warning(f"Failed to read documents.markdown_path: {e}", extra={"doc_id": doc_id})

    if markdown_path is None:
        markdown_path = f"markdown/{doc_id}/raw.md"
        logger.info(f"Falling back to the standard markdown_path: {markdown_path}", extra={"doc_id": doc_id})

    raw_markdown = corrected_markdown

    if raw_markdown is None and markdown_path:
        try:
            raw_content = await storage.load(markdown_path)
            raw_markdown = (
                raw_content.decode("utf-8") if isinstance(raw_content, bytes)
                else raw_content
            )
        except Exception as e:
            logger.error(f"Failed to load the Markdown — reprocessing aborted: {e}", extra={"doc_id": doc_id})
            await _mark_reprocess_failed(session_factory, doc_id)
            return

    if raw_markdown is None:
        logger.error("No Markdown to reprocess — reprocessing aborted", extra={"doc_id": doc_id})
        await _mark_reprocess_failed(session_factory, doc_id)
        return

    from app.pipeline.models import make_reprocess_state
    from app.pipeline.stage2_validate_agent import stage2_validate
    from app.pipeline.stage3_chunk import stage3_chunk
    from app.pipeline.stage4_chunk_validate import stage4_chunk_validate
    from app.pipeline.stage5_metadata_agent import stage5_metadata
    from app.pipeline.stage5b_metadata_validate_agent import stage5b_metadata_validate
    from app.pipeline.stage6_store import stage6_store

    start_validated = skip_validation or (corrected_markdown is None)

    state = make_reprocess_state(
        doc_id=doc_id,
        raw_markdown=raw_markdown,
        markdown_path=markdown_path,
        start_validated=start_validated,
    )

    if corrected_category:
        if state.get("metadata") is None:
            state["metadata"] = {}
        state["metadata"]["category"] = corrected_category
        state["category_is_new"] = False
        state["category_reasoning"] = ""
        state["category_alternatives"] = []

    _doc_uuid = UUID(doc_id)
    _stage6_timeout = int(os.getenv("STAGE6_TIMEOUT_SECONDS", "900"))

    def _harness(
        pipeline_stage: DocPipelineStage,
        agent_name: str,
        timeout: int | None = None,
    ) -> AgentHarness:
        return AgentHarness(
            trace_id=new_pipeline_trace(pipeline_stage, doc_id=_doc_uuid),
            agent_name=agent_name,
            db_session_factory=session_factory,
            doc_id=_doc_uuid,
            timeout=timeout,
        )

    try:
        # Stage 2: validation (only when corrected_markdown is provided)
        if not start_validated:
            try:
                async with _harness(DocPipelineStage.MARKDOWN_VALIDATE, "MarkdownValidateAgent") as h:
                    result = await h.run(stage2_validate, state)
            except Exception:
                raise
            state = {**state, **result}
            if state.get("hitl_required"):
                await _abort_reprocess_with_hitl(
                    session_factory, doc_id, "stage2_validate",
                    state.get("quality_issues") or [],
                )
                return
            if state.get("status") == "failed":
                await _mark_reprocess_failed(session_factory, doc_id)
                return

        # Stage 3: chunking
        async with _harness(DocPipelineStage.CHUNKING, "ChunkingAgent") as h:
            result = await h.run(stage3_chunk, state)
        state = {**state, **result}
        if state.get("status") == "failed":
            return

        # Stage 4: Chunk validation
        async with _harness(DocPipelineStage.CHUNK_VALIDATE, "ChunkValidateAgent") as h:
            result = await h.run(stage4_chunk_validate, state)
        state = {**state, **result}
        if not skip_validation and state.get("hitl_required"):
            await _abort_reprocess_with_hitl(
                session_factory, doc_id, "stage4_chunk_validate",
                state.get("chunk_validation_issues") or [],
            )
            return

        # Stage 5: metadata extraction
        async with _harness(DocPipelineStage.METADATA_EXTRACT, "MetadataExtractAgent") as h:
            result = await h.run(stage5_metadata, state)
        state = {**state, **result}

        # If corrected_category is set, restore the value overwritten by the Stage 5 LLM output
        if corrected_category:
            if state.get("metadata") is None:
                state["metadata"] = {}
            state["metadata"]["category"] = corrected_category
            state["category_is_new"] = False
            state["category_reasoning"] = ""
            state["category_alternatives"] = []

        # Stage 5b: metadata validation
        async with _harness(DocPipelineStage.METADATA_VALIDATE, "MetadataValidateAgent") as h:
            result = await h.run(stage5b_metadata_validate, state)
        state = {**state, **result}
        if not skip_validation and state.get("hitl_required"):
            await _abort_reprocess_with_hitl(
                session_factory, doc_id, "stage5b_metadata_validate",
                state.get("metadata_issues") or [],
            )
            return

        # Stage 6: store (dedicated timeout for large documents)
        async with _harness(
            DocPipelineStage.STORE_ROUTE, "StoreRouteAgent", timeout=_stage6_timeout
        ) as h:
            result = await h.run(
                stage6_store,
                state,
                db_session_factory=session_factory,
                storage=storage,
            )
        state = {**state, **result}

        final_status = state.get("status", "stored")
        async with session_factory() as session:
            await session.execute(
                text("UPDATE documents SET upload_status = :status WHERE doc_id = :doc_id"),
                {"status": final_status, "doc_id": doc_id},
            )
            await session.commit()

        logger.info(
            "Reprocessing done",
            extra={"doc_id": doc_id, "status": final_status},
        )

    except Exception as e:
        logger.error(f"Exception during reprocessing: {e}", extra={"doc_id": doc_id})
        await _mark_reprocess_failed(session_factory, doc_id)


async def _mark_reprocess_failed(
    session_factory: async_sessionmaker[AsyncSession],
    doc_id: str,
) -> None:
    """Update the document status when reprocessing fails."""
    try:
        async with session_factory() as session:
            await session.execute(
                text("UPDATE documents SET upload_status = 'reprocess_failed' WHERE doc_id = :doc_id"),
                {"doc_id": doc_id},
            )
            await session.commit()
    except Exception as e:
        logger.warning(f"Error while updating the reprocessing failure state: {e}")


async def _enqueue_hitl_reprocess(
    session_factory: async_sessionmaker[AsyncSession],
    doc_id: str,
    stage: str,
    issues: list[str],
) -> None:
    """Insert a new item into hitl_queue when HITL is triggered again during reprocessing."""
    reason = ", ".join(issues) if issues else "재처리 중 검증 실패"
    try:
        async with session_factory() as session:
            await session.execute(
                text("""
                    INSERT INTO hitl_queue (doc_id, stage, reason, issues, status)
                    VALUES (:doc_id, :stage, :reason, CAST(:issues AS jsonb), 'pending')
                """),
                {
                    "doc_id": doc_id,
                    "stage": stage,
                    "reason": reason,
                    "issues": json.dumps({"issues": issues}),
                },
            )
            await session.commit()
        logger.info("Sent back to HITL on reprocessing", extra={"doc_id": doc_id, "stage": stage})
    except Exception as e:
        logger.error(f"hitl_queue INSERT failed for reprocessing HITL: {e}", extra={"doc_id": doc_id})


async def _abort_reprocess_with_hitl(
    session_factory: async_sessionmaker[AsyncSession],
    doc_id: str,
    stage_name: str,
    issues: list[str],
) -> None:
    """When HITL is triggered again during reprocessing, add to the queue + set the document status to hitl_pending."""
    logger.warning(f"Reprocessing {stage_name} triggered HITL again", extra={"doc_id": doc_id})
    await _enqueue_hitl_reprocess(session_factory, doc_id, stage_name, issues)
    try:
        async with session_factory() as session:
            await session.execute(
                text("UPDATE documents SET upload_status = 'hitl_pending' WHERE doc_id = :doc_id"),
                {"doc_id": doc_id},
            )
            await session.commit()
    except Exception as e:
        logger.warning(f"Error while updating the hitl_pending state: {e}")
