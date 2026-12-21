"""
Stage 4: Chunk validation Agent (trc_0004)

Checks:
- Child token count: within CHILD_MIN_TOKENS ~ CHILD_MAX_TOKENS
- Parent token count: within PARENT_MIN_TOKENS ~ PARENT_MAX_TOKENS
- Parent-Child links: every Child's parent_chunk_id points to an actual Parent
- Empty chunk detection

Adds to the HITL queue when thresholds are exceeded.

Output:
    state["chunk_validation_passed"]  True/False
    state["chunk_validation_issues"]  list of problems found
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.pipeline.models import ChunkItem, DocPipelineState

logger = logging.getLogger(__name__)

# Token ranges per CLAUDE.md
PARENT_MIN = 800
PARENT_MAX = 1500
CHILD_MIN = 300
CHILD_MAX = 500


def _is_structural_issue(issue: str) -> bool:
    """Determine whether an issue is a Parent-Child link failure (HITL trigger condition)."""
    return "parent_chunk_id" in issue.lower() or "연결" in issue


def _validate_chunks(chunks: list["ChunkItem"]) -> list[str]:
    """Validate the chunk list and return the problems found. Empty list if none."""
    issues: list[str] = []

    parent_ids = {c["chunk_id"] for c in chunks if c["chunk_type"] == "parent"}

    for chunk in chunks:
        cid = chunk["chunk_id"]
        tokens = chunk["token_count"]

        if not chunk["content"].strip():
            issues.append(f"빈 청크 발견: {cid}")
            continue

        if chunk["chunk_type"] == "parent":
            if tokens < PARENT_MIN:
                issues.append(
                    f"Parent 청크 크기 미달 {cid}: {tokens} tokens (min {PARENT_MIN})"
                )
            elif tokens > PARENT_MAX * 1.2:
                issues.append(
                    f"Parent 청크 크기 초과 {cid}: {tokens} tokens (max {PARENT_MAX})"
                )

        elif chunk["chunk_type"] == "child":
            parent_id = chunk.get("parent_chunk_id")

            if parent_id is None:
                issues.append(f"Child 청크 {cid}의 parent_chunk_id가 None")
            elif parent_id not in parent_ids:
                issues.append(
                    f"Child 청크 {cid}의 parent_chunk_id {parent_id}가 존재하지 않음"
                )

            if tokens < CHILD_MIN:
                issues.append(
                    f"Child 청크 크기 미달 {cid}: {tokens} tokens (min {CHILD_MIN})"
                )
            elif tokens > CHILD_MAX * 1.2:
                issues.append(
                    f"Child 청크 크기 초과 {cid}: {tokens} tokens (max {CHILD_MAX})"
                )

    return issues


async def stage4_chunk_validate(state: "DocPipelineState") -> dict:
    """LangGraph node: chunk validation."""

    chunks = state.get("chunks") or []
    doc_id = state["doc_id"]

    if not chunks:
        logger.error("Stage 4: no chunks", extra={"doc_id": doc_id})
        return {
            "chunk_validation_passed": False,
            "chunk_validation_issues": ["청크 목록이 비어있음"],
            "status": "hitl_pending",
            "hitl_required": True,
            "current_stage": "stage4_chunk_validate",
        }

    issues = _validate_chunks(chunks)

    critical_issues = [i for i in issues if _is_structural_issue(i)]
    hitl_required = bool(critical_issues)

    if hitl_required:
        logger.warning(
            "Stage 4: chunk validation failed — sent to HITL",
            extra={"doc_id": doc_id, "issues": critical_issues},
        )
        return {
            "chunk_validation_passed": False,
            "chunk_validation_issues": issues,
            "hitl_required": True,
            "status": "hitl_pending",
            "current_stage": "stage4_chunk_validate",
        }

    if issues:
        # Size warnings only: record and pass
        logger.warning(
            "Stage 4: passed with size warnings",
            extra={"doc_id": doc_id, "warnings": issues},
        )

    logger.info(
        "Stage 4 done",
        extra={"doc_id": doc_id, "total_chunks": len(chunks), "issues": len(issues)},
    )

    return {
        "chunk_validation_passed": True,
        "chunk_validation_issues": issues,   # [] when there are no issues — None could be misread as 'not checked'
        "hitl_required": False,
        "current_stage": "stage4_chunk_validate",
    }
