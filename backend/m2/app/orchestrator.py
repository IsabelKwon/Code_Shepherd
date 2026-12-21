"""m2 mini-orchestrator — end-to-end coordination of one PR.

Flow:
  M2OrchestrateRequest
    → decision.decide()           which analyses to run (may skip)
    → analyzer.analyze() × N       static / security (only those needed)
    → result_mapper                AgentResult → M4EvaluateRequest (named fields)
    → m4_client.evaluate()         /evaluate (analysis results only if it fails or is not configured)
    → M2OrchestrateResponse

Invariants:
  - A failure of the external connection (m4) does not stop the m2 analysis (graceful).
  - Reuses the existing analyzer/contract logic as-is (no duplicate implementation).
"""

from __future__ import annotations

import asyncio
import logging
import time

from app import decision, progress
from app.analyzer import Agent, analyze
from app.clients import kms_client, m4_client
from app.contract import (
    AgentResult,
    KmsSearchRequest,
    M2OrchestrateRequest,
    M2OrchestrateResponse,
    build_agent_result,
    make_timeout_result,
)
from app.db import insert_scan_execution, insert_scan_issues, insert_scan_summary
from app.services import llm_judge, result_mapper, result_persist
from shared.contracts import IssueItem, IssueSummary, M2AnalyzeRequest

log = logging.getLogger(__name__)

# Maximum KMS query length (changed file paths/diff summary)
_KMS_QUERY_MAX = 512


def _stage(task_id: str | None, key: str, status: progress.StageStatus, ms: int | None = None) -> None:
    """Reports the stage to the progress store if there is a task_id (no-op otherwise)."""
    if task_id:
        progress.set_stage(task_id, key, status, ms)


def _ms_since(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


def _context_is_empty(req: M2OrchestrateRequest) -> bool:
    """True if all 3 context fields are empty (to be filled from the KMS)."""
    ctx = req.context
    return not (ctx.architecture_docs or ctx.coding_conventions or ctx.previous_pr_issues)


def _build_kms_query(pr_diff: str) -> str:
    """Extracts the changed file paths from pr_diff and builds a KMS search query.

    Falls back to the start of the diff if there are no paths.
    """
    paths: list[str] = []
    for line in pr_diff.splitlines():
        if line.startswith("+++ b/"):
            paths.append(line[len("+++ b/") :].strip())
    query = " ".join(paths) if paths else pr_diff
    return query[:_KMS_QUERY_MAX]


async def _fill_context_from_kms(req: M2OrchestrateRequest) -> bool:
    """Fills context from the KMS if it is empty. True if filled (graceful).

    Puts the chunk content of the search results in architecture_docs (evidence for the Part 2 LLM-judge).
    Continues with the empty context if m0 /search is not configured or fails.
    """
    if not _context_is_empty(req):
        return False
    kms_req = KmsSearchRequest(
        query=_build_kms_query(req.pr_diff), trace_id=req.trace_id
    )
    resp = await kms_client.search(kms_req)
    if not resp or not resp.results:
        return False
    req.context.architecture_docs = [r.content for r in resp.results]
    return True


def _to_analyze_request(req: M2OrchestrateRequest) -> M2AnalyzeRequest:
    """Orchestrator input → downcast to the single-analysis input (existing contract)."""
    return M2AnalyzeRequest(
        task_id=req.task_id,
        pr_id=req.pr_id,
        pr_diff=req.pr_diff,
        context=req.context,
        developer=req.developer,
        trace_id=req.trace_id,
    )


async def _analyze_tools(
    payload: M2AnalyzeRequest, agent: Agent
) -> tuple[list[IssueItem], IssueSummary, int, str | None]:
    """Only runs the tools. (issues, summary, execution_ms, error) — success if error is None.

    It does not use context, so it is safe to call before the KMS fill.
    """
    try:
        issues, summary, execution_ms = await asyncio.to_thread(
            analyze, payload.pr_diff, agent
        )
        return issues, summary, execution_ms, None
    except Exception as exc:  # noqa: BLE001
        return [], IssueSummary(), 0, f"analyze_failed: {exc}"


async def _judge(
    payload: M2AnalyzeRequest, issues: list[IssueItem]
) -> tuple[list[IssueItem], IssueSummary]:
    """Re-judges severity/suggestion with the LLM-judge, then recalculates summary (graceful).

    With USE_MOCK_LLM=true (default), the original passes through unchanged.
    """
    issues = await llm_judge.judge_issues(issues, payload.context, payload.developer)
    return issues, llm_judge.summarize(issues)


async def _persist_scan(
    payload: M2AnalyzeRequest,
    agent: Agent,
    issues: list[IssueItem],
    summary: IssueSummary,
    execution_ms: int,
) -> None:
    """Saves to scan_executions / scan_issues / scan_summaries (graceful)."""
    try:
        issues_as_dict = [i.model_dump() for i in issues]
        summary_dict = {"critical": summary.critical, "major": summary.major, "minor": summary.minor}
        github_id = payload.developer.id if payload.developer else None
        scan_id = await insert_scan_execution(payload.task_id, payload.pr_id, execution_ms, developer_id=github_id)
        await insert_scan_issues(scan_id, issues_as_dict, agent)
        await insert_scan_summary(scan_id, agent, summary_dict)
    except Exception as exc:  # noqa: BLE001
        log.warning("m2.db.persist_failed agent=%s error=%s", agent, exc)


async def run_single_agent(payload: M2AnalyzeRequest, agent: Agent) -> AgentResult:
    """Runs a single analysis → AgentResult. Empty result on failure (does not stop the pipeline).

    After the analysis, saves to scan_executions / scan_issues / scan_summaries (graceful).
    (For the /analyze/static and /analyze/security endpoints — runs everything from analysis to saving)
    """
    issues, summary, execution_ms, error = await _analyze_tools(payload, agent)
    if error:
        return make_timeout_result(payload, agent, 0, error)

    issues, summary = await _judge(payload, issues)
    result = build_agent_result(payload, agent, issues, summary, execution_ms)
    await _persist_scan(payload, agent, issues, summary, execution_ms)
    return result


async def run_m2_orchestration(
    req: M2OrchestrateRequest, task_id: str | None = None
) -> M2OrchestrateResponse:
    """Analyzes one PR and returns the result together with the m4 verdict.

    If task_id is given, reports the progress of 4 stages (run_tools→vector_search→llm_judge→store)
    to the progress module with measured timings (for live visualization in the frontend). Without task_id
    it behaves the same as a /orchestrate/review call, without reporting.

    The stages match the frontend order. Running the tools (run_tools) needs no context, so it happens
    before the KMS fill (vector_search), and context is filled only just before llm_judge.
    """
    try:
        return await _run_orchestration(req, task_id)
    except Exception as exc:  # noqa: BLE001 — protects the background task
        if task_id:
            progress.fail(task_id, str(exc))
        raise


async def _run_orchestration(
    req: M2OrchestrateRequest, task_id: str | None
) -> M2OrchestrateResponse:
    plan = decision.decide(req.pr_diff)

    if plan.skip:
        if task_id:
            progress.finish(task_id, {"found": False, "staticIssues": 0, "securityIssues": 0, "verdict": None})
        return M2OrchestrateResponse(
            task_id=req.task_id,
            pr_id=req.pr_id,
            status="skip",
            skip_reason=plan.reason,
            trace_id=req.trace_id,
        )

    payload = _to_analyze_request(req)
    agents: list[Agent] = []
    if plan.needs_static:
        agents.append("static_analysis")
    if plan.needs_security:
        agents.append("security_scan")

    # ── Stage 1: run_tools — only runs the static/security tools (no context needed) ──
    # Run both agents concurrently — _analyze_tools uses asyncio.to_thread, so they can run in parallel.
    # Shortens the time to max(static, security) instead of static+security in sequence (same detections).
    _stage(task_id, "run_tools", "running")
    t0 = time.perf_counter()
    raw_list = await asyncio.gather(*(_analyze_tools(payload, ag) for ag in agents))
    raw: dict[Agent, tuple[list[IssueItem], IssueSummary, int, str | None]] = dict(
        zip(agents, raw_list)
    )
    _stage(task_id, "run_tools", "success", _ms_since(t0))

    # ── Stage 2: vector_search — fill supporting context from the KMS (graceful) ──
    _stage(task_id, "vector_search", "running")
    t0 = time.perf_counter()
    kms_used = await _fill_context_from_kms(req)
    payload = _to_analyze_request(req)  # Apply the updated context
    _stage(task_id, "vector_search", "success", _ms_since(t0))

    # ── Stage 3: llm_judge — context-based re-judging + build AgentResult ──
    _stage(task_id, "llm_judge", "running")
    t0 = time.perf_counter()
    results: dict[Agent, AgentResult] = {}
    for ag in agents:
        issues, summary, execution_ms, error = raw[ag]
        if error:
            results[ag] = make_timeout_result(payload, ag, 0, error)
            continue
        issues, summary = await _judge(payload, issues)
        raw[ag] = (issues, summary, execution_ms, None)  # Updated for the store stage
        results[ag] = build_agent_result(payload, ag, issues, summary, execution_ms)
    _stage(task_id, "llm_judge", "success", _ms_since(t0))

    # ── Stage 4: store — persist the scan tables + review_issue ──
    _stage(task_id, "store", "running")
    t0 = time.perf_counter()
    for ag in agents:
        issues, summary, execution_ms, error = raw[ag]
        if error:
            continue
        await _persist_scan(payload, ag, issues, summary, execution_ms)

    static_result = results.get("static_analysis")
    security_result = results.get("security_scan")
    github_id = req.developer.id if req.developer else None
    persisted = await result_persist.persist_issues(
        static_result, github_id, pr_diff=req.pr_diff, pr_id=req.pr_id
    )
    persisted += await result_persist.persist_issues(
        security_result, github_id, pr_diff=req.pr_diff, pr_id=req.pr_id
    )
    _stage(task_id, "store", "success", _ms_since(t0))

    # status: partial if any analysis that ran failed, success if all succeeded
    ran_results = [r for r in (static_result, security_result) if r is not None]
    any_fail = any(r.status == "fail" for r in ran_results)
    status = "partial" if any_fail else "success"

    static_n = len(static_result.issues) if static_result else 0
    security_n = len(security_result.issues) if security_result else 0
    critical_n = sum(
        1 for r in ran_results for i in r.issues if i.severity == "Critical"
    )
    local_verdict = "rework" if critical_n > 0 else ("lgtm" if (static_n + security_n) > 0 else None)

    # Report completion — finish right after store so results do not wait for the m4 call.
    if task_id:
        progress.finish(task_id, {
            "found": (static_n + security_n) > 0,
            "staticIssues": static_n,
            "securityIssues": security_n,
            "verdict": local_verdict,
        })

    # m4 /evaluate (graceful — analysis results only if not configured or on failure)
    m4_req = result_mapper.build_m4_request(
        task_id=req.task_id,
        pr_id=req.pr_id,
        static_result=static_result,
        security_result=security_result,
        developer=req.developer,
        trace_id=req.trace_id,
    )
    m4_resp = await m4_client.evaluate(m4_req)

    return M2OrchestrateResponse(
        task_id=req.task_id,
        pr_id=req.pr_id,
        status=status,
        ran_agents=agents,
        static_analysis=static_result,
        security_scan=security_result,
        m4_called=m4_resp is not None,
        verdict=m4_resp.verdict if m4_resp else None,
        comment_body=m4_resp.comment_body if m4_resp else None,
        persisted=persisted,
        kms_used=kms_used,
        trace_id=req.trace_id,
    )
