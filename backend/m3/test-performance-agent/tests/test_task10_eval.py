"""Task 10 — validation/eval.py TDD tests.

- all 5 fixture issues detected → recall=1.0 / false_alarm=0.0 / PASS
- an issue added to the output → false_alarm increases
- an issue removed from the output → recall < 1.0
"""
from pathlib import Path

import pytest

from contracts import AgentOutput, Issue, SummaryCount
from validation.eval import evaluate

EXPECTED_PATH = str(Path(__file__).parent / "fixtures" / "expected_output.json")


def _make_output(agent: str, issues: list[Issue]) -> AgentOutput:
    return AgentOutput(
        task_id="t1",
        scan_id=1,
        pr_id="PR-001",
        agent=agent,
        issues=issues,
        summary=SummaryCount(
            critical=sum(1 for i in issues if i.severity == "Critical"),
            major=sum(1 for i in issues if i.severity == "Major"),
            minor=sum(1 for i in issues if i.severity == "Minor"),
        ),
    )


# ── the golden 5 issues (match the expected values) ─

_TV_ISSUES = [
    Issue(severity="Major", file="(전체)", line=None, message="cov20%", rule_id="TEST-001"),
    Issue(severity="Minor", file="src/posts.py", line=4, message="get_posts", rule_id="TEST-004"),
    Issue(severity="Minor", file="src/posts.py", line=16, message="find_dups", rule_id="TEST-004"),
]
_PERF_ISSUES = [
    Issue(severity="Major", file="src/posts.py", line=7, message="N+1", rule_id="PERF-002"),
    # NOTE: complexity.py reports loop lineno=18 (expected_output.json has 16 — matching uses rule_id+file)
    Issue(severity="Minor", file="src/posts.py", line=18, message="O(n^2)", rule_id="PERF-001"),
]


def test_eval_fixture_recall_1_pass():
    """All 5 expected issues detected → recall=1.0, false_alarm=0.0, PASS."""
    outputs = [
        _make_output("test_verification", _TV_ISSUES),
        _make_output("performance", _PERF_ISSUES),
    ]
    result = evaluate(outputs, EXPECTED_PATH)
    assert result["recall"] == 1.0
    assert result["false_alarm"] == 0.0
    assert result["pass"] is True


def test_eval_extra_issue_increases_false_alarm():
    """1 issue added to the output → false_alarm > 0."""
    extra_issue = Issue(
        severity="Minor", file="src/posts.py", line=99, message="extra", rule_id="TEST-004"
    )
    outputs = [
        _make_output("test_verification", _TV_ISSUES + [extra_issue]),
        _make_output("performance", _PERF_ISSUES),
    ]
    result = evaluate(outputs, EXPECTED_PATH)
    assert result["false_alarm"] > 0.0


def test_eval_missing_issue_drops_recall():
    """One expected issue removed → recall < 1.0."""
    # Remove TEST-004 get_posts (line=4)
    partial_tv = [
        Issue(severity="Major", file="(전체)", line=None, message="cov", rule_id="TEST-001"),
        Issue(severity="Minor", file="src/posts.py", line=16, message="find_dups", rule_id="TEST-004"),
    ]
    outputs = [
        _make_output("test_verification", partial_tv),
        _make_output("performance", _PERF_ISSUES),
    ]
    result = evaluate(outputs, EXPECTED_PATH)
    assert result["recall"] < 1.0
