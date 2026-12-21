"""
KMS document processing pipeline — LangGraph StateGraph

Runs 7 stages (Stage 1 → 5b → 6) in order; each stage is wrapped in AgentHarness
so LangSmith tracing and PostgreSQL agent_traces records are handled automatically.

HITL branching:
    If hitl_required=True in stage2_validate / stage4_chunk_validate / stage5b_metadata_validate,
    route to the "hitl_pending" node → the pipeline ends

DB layer:
    Do not use asyncpg Pool directly. Use only async_sessionmaker[AsyncSession].
    (Difference from the personal project — see m0 CLAUDE.md section 6)

Usage example:
    from app.pipeline.graph import build_pipeline

    pipeline = build_pipeline(db_session_factory=session_factory, storage=storage)
    result = await pipeline.ainvoke(initial_state)

⚠️  This file can be imported only when all stage1~5b pipeline files exist.
    Currently implemented file: stage6_store.py
    To be implemented: stage1_document_parser_agent, stage2_validate_agent,
               stage3_chunk, stage4_chunk_validate,
               stage5_metadata_agent, stage5b_metadata_validate_agent
"""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING
from uuid import UUID

from langgraph.graph import StateGraph, END
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from shared.harness import AgentHarness
from shared.trace import DocPipelineStage, new_pipeline_trace
from app.pipeline.models import DocPipelineState
from app.pipeline.stage1_document_parser_agent import document_parser_agent
from app.pipeline.stage2_validate_agent import stage2_validate
from app.pipeline.stage3_chunk import stage3_chunk
from app.pipeline.stage4_chunk_validate import stage4_chunk_validate
from app.pipeline.stage5_metadata_agent import stage5_metadata
from app.pipeline.stage5b_metadata_validate_agent import stage5b_metadata_validate
from app.pipeline.stage6_store import stage6_store

if TYPE_CHECKING:
    from app.storage import Storage

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Harness wrapping helpers
# ---------------------------------------------------------------------------

async def _overwrite_trace_as_fail(
    trace_id: str,
    factory: async_sessionmaker[AsyncSession],
    error_msg: str,
) -> None:
    """Retroactively fix the trace when a stage function returns a status='failed' dict without raising."""
    try:
        async with factory() as session:
            await session.execute(
                text("""
                    UPDATE agent_traces
                    SET status        = 'fail',
                        error_message = :error_message
                    WHERE trace_id = :trace_id
                """),
                {"trace_id": trace_id, "error_message": error_msg},
            )
            await session.commit()
    except Exception as e:
        logger.warning(
            "Error while recording the failure in agent_traces retroactively (ignored)",
            extra={"trace_id": trace_id, "error": str(e)},
        )


def _wrap_with_harness(
    stage: DocPipelineStage,
    agent_name: str,
    fn,
    _factory: async_sessionmaker[AsyncSession],
    **fn_kwargs,
):
    """
    Wrap a LangGraph node function in AgentHarness.
    The harness handles timeouts and agent_traces records.
    If fn_kwargs includes db_session_factory, it is also passed to fn (stage6_store etc.).

    Even when a stage function returns a {"status": "failed"} dict without raising
    (errors absorbed by an internal try-except), agent_traces is retroactively updated to "fail".
    """
    async def _node(state: DocPipelineState, **_) -> dict:
        trace_id = new_pipeline_trace(stage, UUID(state["doc_id"]))
        try:
            result: dict = {}
            async with AgentHarness(
                trace_id=trace_id,
                agent_name=agent_name,
                db_session_factory=_factory,
                doc_id=UUID(state["doc_id"]),
            ) as harness:
                result = await harness.run(fn, state, **fn_kwargs)
            # Retroactively fix the trace when the stage returned failed without raising
            if isinstance(result, dict) and result.get("status") == "failed":
                error_msg = result.get("error") or f"{agent_name} 실패 (오류 메시지 없음)"
                await _overwrite_trace_as_fail(trace_id, _factory, error_msg)
            return result
        except Exception as e:
            logger.error(
                f"{agent_name} failed",
                extra={"doc_id": state["doc_id"], "error": str(e)},
            )
            return {
                "status": "failed",
                "error": f"{agent_name}: {e}",
                "current_stage": stage.value,
            }

    _node.__name__ = agent_name
    return _node


# ---------------------------------------------------------------------------
# HITL branching routers
# ---------------------------------------------------------------------------

def _route_after_validate(state: DocPipelineState) -> str:
    """Decide the next node after Stage 2 based on whether HITL is needed."""
    if state.get("hitl_required") or state.get("status") == "hitl_pending":
        return "hitl_pending"
    if state.get("status") == "failed":
        return END
    return "stage3_chunk"


def _route_after_chunk_validate(state: DocPipelineState) -> str:
    """Decide the next node after Stage 4 based on whether HITL is needed."""
    if state.get("hitl_required") or state.get("status") == "hitl_pending":
        return "hitl_pending"
    if state.get("status") == "failed":
        return END
    return "stage5_metadata"


def _route_after_metadata_validate(state: DocPipelineState) -> str:
    """Decide the next node after Stage 5b based on whether HITL is needed."""
    if state.get("hitl_required") or state.get("status") == "hitl_pending":
        return "hitl_pending"
    if state.get("status") == "failed":
        return END
    return "stage6_store"


async def _hitl_pending_node(state: DocPipelineState) -> dict:
    """HITL pending state — the pipeline ends. A person must review before it resumes."""
    logger.warning(
        "Waiting for HITL — pipeline stopped",
        extra={
            "doc_id": state["doc_id"],
            "quality_score": state.get("quality_score"),
            "quality_issues": state.get("quality_issues"),
            "chunk_issues": state.get("chunk_validation_issues"),
        },
    )
    return {"status": "hitl_pending", "current_stage": "hitl_pending"}


async def _insert_hitl_queue(
    db_session_factory: async_sessionmaker[AsyncSession],
    state: DocPipelineState,
) -> None:
    """Insert a HITL item into the hitl_queue table."""
    current_stage = state.get("current_stage", "")
    doc_id = UUID(state["doc_id"])

    if "stage2" in current_stage:
        stage = "stage2_validate"
        reason_list: list[str] = state.get("quality_issues") or []
        quality_score: float | None = state.get("quality_score")
        issues = {
            "quality_issues": reason_list,
            "markdown_storage_path": state.get("markdown_storage_path"),
        }
    elif "stage5b" in current_stage:
        stage = "stage5b_metadata_validate"
        reason_list = state.get("metadata_issues") or []
        quality_score = state.get("metadata_score")
        issues = {
            "issues": reason_list,
            "metadata": state.get("metadata"),
            "markdown_storage_path": state.get("markdown_storage_path"),
            "category_reasoning": state.get("category_reasoning", ""),
            "category_alternatives": state.get("category_alternatives", []),
        }
    else:
        stage = "stage4_chunk_validate"
        reason_list = state.get("chunk_validation_issues") or []
        quality_score = None
        issues = {
            "chunk_issues": reason_list,
            "markdown_storage_path": state.get("markdown_storage_path"),
        }

    reason = ", ".join(reason_list) if reason_list else "품질 기준 미달"

    try:
        async with db_session_factory() as session:
            await session.execute(
                text("""
                    INSERT INTO hitl_queue
                        (doc_id, stage, reason, quality_score, issues, status)
                    VALUES
                        (:doc_id, :stage, :reason, :quality_score, CAST(:issues AS jsonb), 'pending')
                """),
                {
                    "doc_id": str(doc_id),
                    "stage": stage,
                    "reason": reason,
                    "quality_score": quality_score,
                    "issues": json.dumps(issues, ensure_ascii=False),
                },
            )
            # Save the parsing information known when HITL is triggered into documents
            await session.execute(
                text("""
                    UPDATE documents
                    SET file_type         = COALESCE(file_type,         :file_type),
                        parser_used       = COALESCE(parser_used,       :parser_used),
                        original_filename = COALESCE(original_filename, :original_filename)
                    WHERE doc_id = :doc_id
                """),
                {
                    "file_type": state.get("file_type"),
                    "parser_used": state.get("parser_used"),
                    "original_filename": state.get("original_filename"),
                    "doc_id": str(doc_id),
                },
            )
            await session.commit()
        logger.info(
            "hitl_queue INSERT done",
            extra={"doc_id": state["doc_id"], "stage": stage},
        )
    except Exception as e:
        logger.error(
            f"hitl_queue INSERT failed: {e}",
            extra={"doc_id": state["doc_id"]},
        )


# ---------------------------------------------------------------------------
# Pipeline builder
# ---------------------------------------------------------------------------

def build_pipeline(
    db_session_factory: async_sessionmaker[AsyncSession],
    storage: "Storage",
):
    """
    Create and compile the LangGraph for the KMS document processing pipeline.

    Args:
        db_session_factory: SQLAlchemy async_sessionmaker
            (records agent_traces + documents + chunks + embeddings)
        storage: Storage implementation (GCSStorage or LocalStorage)

    Returns:
        The compiled LangGraph StateGraph
    """
    graph = StateGraph(DocPipelineState)

    # --- Register nodes ---
    graph.add_node(
        "stage1_document_parser",
        _wrap_with_harness(
            DocPipelineStage.MARKDOWN_CONVERT,
            "DocumentParserAgent",
            document_parser_agent,
            db_session_factory,
            storage=storage,
        ),
    )
    graph.add_node(
        "stage2_validate",
        _wrap_with_harness(
            DocPipelineStage.MARKDOWN_VALIDATE,
            "MarkdownValidateAgent",
            stage2_validate,
            db_session_factory,
        ),
    )
    graph.add_node(
        "stage3_chunk",
        _wrap_with_harness(
            DocPipelineStage.CHUNKING,
            "ChunkingAgent",
            stage3_chunk,
            db_session_factory,
        ),
    )
    graph.add_node(
        "stage4_chunk_validate",
        _wrap_with_harness(
            DocPipelineStage.CHUNK_VALIDATE,
            "ChunkValidateAgent",
            stage4_chunk_validate,
            db_session_factory,
        ),
    )
    graph.add_node(
        "stage5_metadata",
        _wrap_with_harness(
            DocPipelineStage.METADATA_EXTRACT,
            "MetadataExtractAgent",
            stage5_metadata,
            db_session_factory,
        ),
    )
    graph.add_node(
        "stage5b_metadata_validate",
        _wrap_with_harness(
            DocPipelineStage.METADATA_VALIDATE,
            "MetadataValidateAgent",
            stage5b_metadata_validate,
            db_session_factory,
        ),
    )
    graph.add_node(
        "stage6_store",
        _wrap_with_harness(
            DocPipelineStage.STORE_ROUTE,
            "StoreRouteAgent",
            stage6_store,
            db_session_factory,
            db_session_factory=db_session_factory,
            storage=storage,
        ),
    )

    # hitl_pending node: ends the pipeline after the DB INSERT
    async def _hitl_with_db(state: DocPipelineState) -> dict:
        await _insert_hitl_queue(db_session_factory, state)
        return await _hitl_pending_node(state)

    graph.add_node("hitl_pending", _hitl_with_db)

    # --- Connect edges ---
    graph.set_entry_point("stage1_document_parser")

    graph.add_edge("stage1_document_parser", "stage2_validate")

    graph.add_conditional_edges(
        "stage2_validate",
        _route_after_validate,
        {
            "stage3_chunk": "stage3_chunk",
            "hitl_pending": "hitl_pending",
            END: END,
        },
    )

    graph.add_edge("stage3_chunk", "stage4_chunk_validate")

    graph.add_conditional_edges(
        "stage4_chunk_validate",
        _route_after_chunk_validate,
        {
            "stage5_metadata": "stage5_metadata",
            "hitl_pending": "hitl_pending",
            END: END,
        },
    )

    graph.add_edge("stage5_metadata", "stage5b_metadata_validate")

    graph.add_conditional_edges(
        "stage5b_metadata_validate",
        _route_after_metadata_validate,
        {
            "stage6_store": "stage6_store",
            "hitl_pending": "hitl_pending",
            END: END,
        },
    )

    graph.add_edge("stage6_store", END)
    graph.add_edge("hitl_pending", END)

    return graph.compile()
