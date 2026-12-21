"""B6: main.py — aggregator → llm_refiner → github_poster orchestration."""
from __future__ import annotations

from unittest.mock import patch, MagicMock
import pytest

from contracts import AgentOutput, CombinedIssue, Developer, Issue, ReviewReport, SummaryCount


# ── helpers ──────────────────────────────────────────────────────────────────

def _make_output(
    agent: str = "static_security",
    scan_id: int = 1,
    pr_id: str = "PR-001",
    issues: list | None = None,
) -> AgentOutput:
    return AgentOutput(
        task_id=f"task-{agent}",
        scan_id=scan_id,
        pr_id=pr_id,
        agent=agent,
        issues=issues or [],
    )


def _make_issue(severity: str = "Major", rule_id: str = "R1", file: str = "a.py", line: int = 1) -> Issue:
    return Issue(
        severity=severity,
        file=file,
        line=line,
        message="test issue",
        rule_id=rule_id,
        suggestion="fix it",
    )


PR_URL = "https://github.com/acme/repo/pull/1"
DEV = Developer(name="alice", skill_level="mid")


# ── normal flow ───────────────────────────────────────────────────────────────

class TestNormalFlow:
    """aggregator → llm_refiner → github_poster each called once, returns a ReviewReport."""

    def test_aggregator_called_once(self):
        """aggregate() is called exactly once."""
        import main
        outputs = [_make_output()]
        agg_result = ([], "lgtm", SummaryCount())

        with patch.object(main, "aggregate", return_value=agg_result) as mock_agg, \
             patch.object(main, "refine", return_value="## ok"), \
             patch.object(main, "post_comment", return_value={"mode": "dry_run", "path": "x"}):
            main.run_review(outputs, DEV, PR_URL)
            mock_agg.assert_called_once_with(outputs)

    def test_refine_called_once_with_correct_args(self):
        """refine(issues, verdict, skill_level) is called once."""
        import main
        issues = [CombinedIssue(severity="Major", file="a.py", line=1, message="m", rule_id="R")]
        agg_result = (issues, "rework", SummaryCount(major=1))

        with patch.object(main, "aggregate", return_value=agg_result), \
             patch.object(main, "refine", return_value="## md") as mock_ref, \
             patch.object(main, "post_comment", return_value={"mode": "dry_run", "path": "x"}):
            main.run_review([_make_output()], DEV, PR_URL)
            mock_ref.assert_called_once_with(issues, "rework", DEV.skill_level)

    def test_post_comment_called_once(self):
        """post_comment(pr_url, comment_md) is called once."""
        import main
        agg_result = ([], "lgtm", SummaryCount())

        with patch.object(main, "aggregate", return_value=agg_result), \
             patch.object(main, "refine", return_value="## review") as _, \
             patch.object(main, "post_comment", return_value={"mode": "dry_run", "path": "x"}) as mock_post:
            main.run_review([_make_output()], DEV, PR_URL)
            mock_post.assert_called_once_with(PR_URL, "## review")

    def test_returns_review_report(self):
        """The return value is a ReviewReport instance."""
        import main
        agg_result = ([], "lgtm", SummaryCount())

        with patch.object(main, "aggregate", return_value=agg_result), \
             patch.object(main, "refine", return_value="## lgtm"), \
             patch.object(main, "post_comment", return_value={"mode": "dry_run", "path": "x"}):
            result = main.run_review([_make_output()], DEV, PR_URL)
            assert isinstance(result, ReviewReport)

    def test_gh_response_stored_in_report(self):
        """gh_response is stored in ReviewReport.gh_response."""
        import main
        agg_result = ([], "lgtm", SummaryCount())
        gh_resp = {"mode": "dry_run", "path": ".dry_run_comments/PR-1.md"}

        with patch.object(main, "aggregate", return_value=agg_result), \
             patch.object(main, "refine", return_value="## ok"), \
             patch.object(main, "post_comment", return_value=gh_resp):
            result = main.run_review([_make_output()], DEV, PR_URL)
            assert result.gh_response == gh_resp


# ── escalate → escalation_needed ─────────────────────────────────────────────

class TestEscalate:
    def test_escalate_verdict_sets_escalation_needed(self):
        """verdict=escalate → ReviewReport.escalation_needed=True."""
        import main
        critical_issue = CombinedIssue(
            severity="Critical", file="a.py", line=1, message="crit", rule_id="C1"
        )
        agg_result = ([critical_issue], "escalate", SummaryCount(critical=1))

        with patch.object(main, "aggregate", return_value=agg_result), \
             patch.object(main, "refine", return_value="## escalate"), \
             patch.object(main, "post_comment", return_value={"mode": "dry_run", "path": "x"}):
            result = main.run_review([_make_output()], DEV, PR_URL)
            assert result.escalation_needed is True

    def test_lgtm_verdict_escalation_false(self):
        """verdict=lgtm → escalation_needed=False."""
        import main
        agg_result = ([], "lgtm", SummaryCount())

        with patch.object(main, "aggregate", return_value=agg_result), \
             patch.object(main, "refine", return_value="## lgtm"), \
             patch.object(main, "post_comment", return_value={"mode": "dry_run", "path": "x"}):
            result = main.run_review([_make_output()], DEV, PR_URL)
            assert result.escalation_needed is False


# ── LLM failure → heuristic fallback ──────────────────────────────────────────

class TestLLMFailureFallback:
    """Even if refine() raises, the flow is not broken and continues with the heuristic fallback."""

    def test_llm_failure_does_not_raise(self):
        """refine() exception → the whole run_review completes without an exception."""
        import main
        agg_result = ([], "lgtm", SummaryCount())

        with patch.object(main, "aggregate", return_value=agg_result), \
             patch.object(main, "refine", side_effect=RuntimeError("LLM timeout")), \
             patch.object(main, "post_comment", return_value={"mode": "dry_run", "path": "x"}):
            result = main.run_review([_make_output()], DEV, PR_URL)
            assert isinstance(result, ReviewReport)

    def test_llm_failure_comment_md_not_empty(self):
        """Heuristic fallback after an LLM failure → comment_md is not an empty string."""
        import main
        issues = [CombinedIssue(severity="Major", file="a.py", line=5, message="msg", rule_id="R1")]
        agg_result = (issues, "rework", SummaryCount(major=1))

        with patch.object(main, "aggregate", return_value=agg_result), \
             patch.object(main, "refine", side_effect=Exception("API error")), \
             patch.object(main, "post_comment", return_value={"mode": "dry_run", "path": "x"}):
            result = main.run_review([_make_output()], DEV, PR_URL)
            assert result.comment_md != ""

    def test_llm_failure_post_still_called(self):
        """post_comment is still called after an LLM failure (the flow continues)."""
        import main
        agg_result = ([], "lgtm", SummaryCount())

        with patch.object(main, "aggregate", return_value=agg_result), \
             patch.object(main, "refine", side_effect=Exception("timeout")), \
             patch.object(main, "post_comment", return_value={"mode": "dry_run", "path": "x"}) as mock_post:
            main.run_review([_make_output()], DEV, PR_URL)
            mock_post.assert_called_once()


# ── GitHub failure → error propagates ─────────────────────────────────────────

class TestGithubFailure:
    """If post_comment() raises GithubPosterError, run_review also propagates the error."""

    def test_github_error_propagates(self):
        """post_comment() exception → the same exception propagates from run_review."""
        import main
        from github_poster import GithubPosterError
        agg_result = ([], "lgtm", SummaryCount())

        with patch.object(main, "aggregate", return_value=agg_result), \
             patch.object(main, "refine", return_value="## ok"), \
             patch.object(main, "post_comment", side_effect=GithubPosterError("401")):
            with pytest.raises(GithubPosterError):
                main.run_review([_make_output()], DEV, PR_URL)
