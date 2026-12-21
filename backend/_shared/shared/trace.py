"""trace_id generation utilities.

Per PRD section 7:
  Document pipeline: trc_0001_{doc_id_8hex} (unique per document)
  PR review pipeline: pr_{uuid} (newly generated per request)
  Agent subtask: {prefix}_{agent}_{4hex}

Note: new_pipeline_trace() must receive a doc_id for traces to be separated per document.
Calling it without doc_id returns a fixed value (trc_0001 etc.), in which case
documents overwrite each other in the agent_traces table.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from uuid import UUID


class DocPipelineStage(str, Enum):
    """trace_id prefixes for the 7 document pipeline stages — PRD section 7 Trace ID scheme."""

    MARKDOWN_CONVERT = "trc_0001"
    MARKDOWN_VALIDATE = "trc_0002"
    CHUNKING = "trc_0003"
    CHUNK_VALIDATE = "trc_0004"
    METADATA_EXTRACT = "trc_0005"
    METADATA_VALIDATE = "trc_0005b"
    STORE_ROUTE = "trc_0006"


def new_pipeline_trace(stage: DocPipelineStage, doc_id: UUID | None = None) -> str:
    """Return the document pipeline trace_id.

    Passing doc_id generates a trace_id unique to the document (recommended).
    Format: trc_0001_3a9f1c2b  (stage prefix + first 8 characters of doc_id)

    Calling without doc_id returns a fixed value (trc_0001).
    The agent_traces.trace_id PRIMARY KEY conflict then overwrites earlier records,
    so always pass doc_id in production.
    """
    if doc_id is None:
        return stage.value
    short = str(doc_id).replace("-", "")[:8]
    return f"{stage.value}_{short}"


def new_pr_trace() -> str:
    """Generate a unique trace_id for each PR review request.

    Format: pr_{12-digit hex}
    Example: pr_3a9f1c2b44e0
    """
    return f"pr_{uuid.uuid4().hex[:12]}"


def new_sub_trace(parent_trace_id: str, agent_name: str) -> str:
    """Generate a sub trace_id for each parallel agent.

    Format: {parent_trace_id}_{agent_name}_{4-digit hex}
    Example: pr_3a9f1c2b44e0_static_analysis_a1b2

    Used to tell agents apart when Dev2/3 run asyncio.gather.
    """
    suffix = uuid.uuid4().hex[:4]
    safe_name = agent_name.lower().replace(" ", "_")
    return f"{parent_trace_id}_{safe_name}_{suffix}"


def trace_metadata(trace_id: str, agent_name: str, doc_id: str | None = None) -> dict:
    """Return the common dictionary to add to LangSmith run metadata.

    Putting it in the metadata field of the LangGraph config
    makes runs searchable by trace_id in the LangSmith dashboard.
    """
    meta: dict = {
        "trace_id": trace_id,
        "agent_name": agent_name,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    if doc_id:
        meta["doc_id"] = doc_id
    return meta
