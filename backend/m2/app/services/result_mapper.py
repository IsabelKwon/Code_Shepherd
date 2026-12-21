"""Converts m2 AgentResult → m4 input contract (M4EvaluateRequest).

AgentResult is a superset of M2AnalyzeResponse, so only the compatible fields are picked for the downcast.
The m3 slots (test_verification/performance) stay None until Phase 2.
"""

from __future__ import annotations

from app.contract import AgentResult
from shared.contracts import (
    DeveloperProfile,
    M2AnalyzeResponse,
    M4EvaluateRequest,
)


def to_analyze_response(result: AgentResult | None) -> M2AnalyzeResponse | None:
    """AgentResult → M2AnalyzeResponse (the format m4 receives). None passes through."""
    if result is None:
        return None
    return M2AnalyzeResponse(
        task_id=result.task_id,
        agent=result.agent,
        issues=result.issues,
        summary=result.summary,
        execution_ms=result.execution_ms,
    )


def build_m4_request(
    task_id: str,
    pr_id: str,
    static_result: AgentResult | None,
    security_result: AgentResult | None,
    developer: DeveloperProfile | None,
    trace_id: str | None,
) -> M4EvaluateRequest:
    """Combines the 2 m2 results into the m4 named-field contract (test/perf = None)."""
    return M4EvaluateRequest(
        task_id=task_id,
        pr_id=pr_id,
        static_analysis=to_analyze_response(static_result),
        security_scan=to_analyze_response(security_result),
        test_verification=None,
        performance=None,
        developer=developer,
        trace_id=trace_id,
    )
