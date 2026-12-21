"""MODULE_CONTRACT §Module 2 — AgentResult contract implementation.

Creates and validates the m2 output contract (AgentResult) defined in
docs/MODULE_CONTRACT.md (and backend/m2/MODULE_CONTRACT.md).

Design principles (backward compatibility):
  - AgentResult is a **superset** of the existing M2AnalyzeResponse
    (task_id/agent/issues/summary/execution_ms). m1 deserializes with `M2AnalyzeResponse(**resp.json())`, and
    the Pydantic v2 default (extra="ignore") ignores the additional contract fields.
  - So introducing this module does not break the m1/m3 call paths.
"""

from __future__ import annotations

import secrets
from typing import Literal

from pydantic import BaseModel, Field

from shared.contracts import (
    AnalysisContext,
    DeveloperProfile,
    IssueItem,
    IssueSummary,
    M2AnalyzeRequest,
)

Agent = Literal["static_analysis", "security_scan"]

# agent → agent name in the contract (MODULE_CONTRACT agent_name)
_AGENT_NAME: dict[Agent, str] = {
    "static_analysis": "StaticAnalysisAgent",
    "security_scan": "SecurityScanAgent",
}

# rule_id prefix — tool origin (3rd validation rule)
_VALID_RULE_PREFIXES = ("SA-", "JS-", "SEC-", "OWASP-")


class AgentResult(BaseModel):
    """MODULE_CONTRACT §Module 2 output contract (superset of M2AnalyzeResponse)."""

    # ── M2AnalyzeResponse compatible fields (backward compatibility guaranteed) ──
    task_id: str
    agent: Agent
    issues: list[IssueItem] = Field(default_factory=list)
    summary: IssueSummary = Field(default_factory=IssueSummary)
    execution_ms: int = 0

    # ── Additional MODULE_CONTRACT AgentResult fields ──
    trace_id: str | None = None
    sub_trace_id: str | None = None
    agent_name: Literal["StaticAnalysisAgent", "SecurityScanAgent"]
    module_id: Literal["module_2"] = "module_2"
    status: Literal["success", "fail", "hitl_pending"] = "success"
    validation_result: Literal["pass", "fail", "skip"] = "pass"
    error_message: str | None = None
    next_agent: None = None


class M2OrchestrateRequest(BaseModel):
    """m2 mini-orchestrator input — end-to-end analysis request for one PR.

    Keeps the fields compatible with the existing M2AnalyzeRequest, and also takes
    repository/pr_number, which orchestration needs (used in the webhook/persistence steps).
    """

    task_id: str
    pr_id: str
    pr_diff: str
    repository: str | None = None  # "owner/repo" — persistence/comment target
    pr_number: int | None = None
    context: AnalysisContext = Field(default_factory=AnalysisContext)
    developer: DeveloperProfile | None = None  # developer.id = github_id
    trace_id: str | None = None


class M2OrchestrateResponse(BaseModel):
    """m2 mini-orchestrator output — 2 analysis results + m4 verdict (if any)."""

    task_id: str
    pr_id: str
    status: Literal["success", "skip", "partial", "fail"] = "success"
    ran_agents: list[Agent] = Field(default_factory=list)
    skip_reason: str | None = None

    static_analysis: AgentResult | None = None
    security_scan: AgentResult | None = None

    # m4 /evaluate result (None if the call fails or is not configured — graceful)
    m4_called: bool = False
    verdict: Literal["lgtm", "rework", "escalate"] | None = None
    comment_body: str | None = None

    # Number of issues persisted to review_issue (0 if persistence is disabled or fails — graceful)
    persisted: int = 0

    # Whether the KMS context was filled (False if m0 /search is not configured or fails — graceful)
    kms_used: bool = False

    trace_id: str | None = None
    error_message: str | None = None


# ---------------------------------------------------------------------------
# m0 KMS search contract (m2 → m0)
#
# Request/response shape used when m2 fetches analysis context (architecture chunks etc.) from the m0 KMS.
# The actual m0 endpoint is GET /kms/search?q=&limit=&category= (kms_routes.py), and only a
# subset (chunk_id/content/score) of the response SearchResponse{query, results[chunk_id, content, score, ...], total}
# is used.
# The contract is kept inside m2 and will move to the shared contract once agreed with the m0 owner.
# (The query→q, top_k→limit mapping is done in kms_client)
# ---------------------------------------------------------------------------

class KmsSearchRequest(BaseModel):
    """m0 KMS search request — query for pgVector similarity search."""

    query: str  # Query based on a pr_diff summary or the changed file paths (→ m0 q)
    top_k: int = 3  # → m0 limit (1~20)
    trace_id: str | None = None


class KmsSearchResult(BaseModel):
    chunk_id: str
    content: str
    score: float = 0.0


class KmsSearchResponse(BaseModel):
    results: list[KmsSearchResult] = Field(default_factory=list)


def make_sub_trace_id(trace_id: str | None, agent: Agent) -> str:
    """Creates a Sub-trace ID — pattern: ``pr_{12hex}_{agent}_{4hex}``.

    If m1 passes a trace_id with the ``pr_`` prefix, its base is reused;
    otherwise a new 12-digit hex base is created.
    """
    base = trace_id if (trace_id and trace_id.startswith("pr_")) else f"pr_{secrets.token_hex(6)}"
    return f"{base}_{agent}_{secrets.token_hex(2)}"


def validate_result(
    issues: list[IssueItem], execution_ms: int
) -> Literal["pass", "fail", "skip"]:
    """Runs the 2nd and 3rd checks of the contract's validation_rule.

    - 2nd: execution_ms > 0, issues list type check
    - 3rd: rule_id format check (SA-/JS-/SEC-/OWASP- prefix)

    Returns:
        "skip" — no issues (nothing to validate)
        "fail" — execution_ms<=0 or a rule_id with an invalid format exists
        "pass" — issues exist + every rule_id format is valid
    """
    if execution_ms <= 0:
        return "fail"
    if not issues:
        return "skip"
    for issue in issues:
        rid = issue.rule_id or ""
        if not rid.startswith(_VALID_RULE_PREFIXES):
            return "fail"
    return "pass"


def build_agent_result(
    payload: M2AnalyzeRequest,
    agent: Agent,
    issues: list[IssueItem],
    summary: IssueSummary,
    execution_ms: int,
) -> AgentResult:
    """Converts the analysis result to the contract AgentResult."""
    exec_ms = max(execution_ms, 1)  # Contract 2nd check: execution_ms > 0
    vr = validate_result(issues, exec_ms)
    return AgentResult(
        task_id=payload.task_id,
        agent=agent,
        issues=issues,
        summary=summary,
        execution_ms=exec_ms,
        trace_id=payload.trace_id,
        sub_trace_id=make_sub_trace_id(payload.trace_id, agent),
        agent_name=_AGENT_NAME[agent],
        status="fail" if vr == "fail" else "success",
        validation_result=vr,
        error_message=None,
    )


def make_timeout_result(
    payload: M2AnalyzeRequest,
    agent: Agent,
    execution_ms: int,
    error: str,
) -> AgentResult:
    """Contract retry/error_rule — empty AgentResult (status=fail) on a timeout or analysis failure.

    Returns an empty result without stopping the pipeline, so m1 can continue.
    """
    return AgentResult(
        task_id=payload.task_id,
        agent=agent,
        issues=[],
        summary=IssueSummary(),
        execution_ms=max(execution_ms, 1),
        trace_id=payload.trace_id,
        sub_trace_id=make_sub_trace_id(payload.trace_id, agent),
        agent_name=_AGENT_NAME[agent],
        status="fail",
        validation_result="skip",
        error_message=error,
    )
