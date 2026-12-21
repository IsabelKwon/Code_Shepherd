"""Aggregates M2 + M3 AgentOutput → (combined_issues, verdict, summary)."""
from __future__ import annotations

from typing import Literal

from contracts import AgentOutput, CombinedIssue, SummaryCount
from config.settings import CRITICAL_ESCALATE_THRESHOLD, MAJOR_REWORK_THRESHOLD


def aggregate(
    outputs: list[AgentOutput],
) -> tuple[list[CombinedIssue], Literal["lgtm", "rework", "escalate"], SummaryCount]:
    """Combines several AgentOutputs into one and decides the verdict.

    Args:
        outputs: list of M2 (static, security) + M3 (test, performance) AgentOutputs

    Returns:
        (combined_issues, verdict, summary) 3-tuple

    Raises:
        ValueError: when different scan_ids are mixed
    """
    if not outputs:
        return [], "lgtm", SummaryCount()

    # Check scan_id consistency
    scan_ids = {o.scan_id for o in outputs}
    if len(scan_ids) > 1:
        raise ValueError(f"scan_id mismatch — only one scan_id is allowed: {sorted(scan_ids)}")

    # Collect issues, removing duplicates by the (rule_id, file, line) key
    seen: set[tuple[str, str, int | None]] = set()
    combined: list[CombinedIssue] = []
    for output in outputs:
        for issue in output.issues:
            key = (issue.rule_id, issue.file, issue.line)
            if key not in seen:
                seen.add(key)
                combined.append(
                    CombinedIssue(
                        severity=issue.severity,
                        file=issue.file,
                        line=issue.line,
                        message=issue.message,
                        rule_id=issue.rule_id,
                        suggestion=issue.suggestion,
                        source_agent=output.agent,
                        rag_context=issue.rag_context,  # Pass on the in-house guide — RAG §6
                    )
                )

    # severity counts
    critical = sum(1 for i in combined if i.severity == "Critical")
    major = sum(1 for i in combined if i.severity == "Major")
    minor = sum(1 for i in combined if i.severity == "Minor")
    summary = SummaryCount(critical=critical, major=major, minor=minor)

    # Decide the verdict (Critical first)
    if critical >= CRITICAL_ESCALATE_THRESHOLD:
        verdict: Literal["lgtm", "rework", "escalate"] = "escalate"
    elif major >= MAJOR_REWORK_THRESHOLD:
        verdict = "rework"
    else:
        verdict = "lgtm"

    return combined, verdict, summary
