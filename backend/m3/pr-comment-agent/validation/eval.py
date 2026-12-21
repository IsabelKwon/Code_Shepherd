"""validation/eval.py — E2E validation of the pr-comment-agent MVP with fixtures.

Usage:
    py validation/eval.py               # uses the default fixtures path
    py validation/eval.py path/out.json path/expected.json

Checks:
  1. the verdict matches expected_verdict.json
  2. the issue counts (critical/major/minor/total) match
  3. checks that the dry-run file .dry_run_comments/PR-{n}.md is created
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# Add the pr-comment-agent root directory to sys.path (when run directly)
_ROOT = Path(__file__).parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from contracts import AgentOutput, Developer, ReviewReport
from main import run_review


_FIXTURES_DIR = Path(__file__).parent / "fixtures"
_DEFAULT_SAMPLE = _FIXTURES_DIR / "sample_outputs.json"
_DEFAULT_EXPECTED = _FIXTURES_DIR / "expected_verdict.json"
_DEFAULT_PR_URL = "https://github.com/acme/repo/pull/1"


def main(
    sample_outputs_path: str | None = None,
    expected_verdict_path: str | None = None,
    pr_url: str = _DEFAULT_PR_URL,
) -> ReviewReport:
    """Reads the fixtures, runs run_review and validates the result.

    Args:
        sample_outputs_path: AgentOutput JSON path (default fixtures if None).
        expected_verdict_path: expected verdict JSON path (default fixtures if None).
        pr_url: GitHub PR URL (handled as a dry run without a token).

    Returns:
        The ReviewReport that was produced.

    Raises:
        AssertionError: when the verdict or issue count differs from the expected value.
    """
    sample_path = Path(sample_outputs_path) if sample_outputs_path else _DEFAULT_SAMPLE
    expected_path = Path(expected_verdict_path) if expected_verdict_path else _DEFAULT_EXPECTED

    # 1. Load the fixtures
    outputs_data = json.loads(sample_path.read_text(encoding="utf-8"))
    outputs = [AgentOutput(**entry) for entry in outputs_data]

    expected = json.loads(expected_path.read_text(encoding="utf-8"))

    # Extract the PR number from the URL and adjust pr_url
    if pr_url == _DEFAULT_PR_URL and outputs:
        pr_id = outputs[0].pr_id  # e.g. "PR-001"
        pr_num = pr_id.lstrip("PR-") or "1"
        pr_url = f"https://github.com/acme/repo/pull/{pr_num}"

    developer = Developer(name="eval-dev", skill_level="mid")

    # 2. Run
    report = run_review(outputs, developer, pr_url)

    # 3. Check the verdict
    expected_verdict = expected["verdict"]
    assert report.verdict == expected_verdict, (
        f"verdict mismatch: got={report.verdict!r}  expected={expected_verdict!r}"
    )

    # 4. Check the issue counts
    counts = expected["issue_count"]
    assert report.summary.critical == counts["critical"], (
        f"critical mismatch: got={report.summary.critical}  expected={counts['critical']}"
    )
    assert report.summary.major == counts["major"], (
        f"major mismatch: got={report.summary.major}  expected={counts['major']}"
    )
    assert report.summary.minor == counts["minor"], (
        f"minor mismatch: got={report.summary.minor}  expected={counts['minor']}"
    )
    total = report.summary.critical + report.summary.major + report.summary.minor
    assert total == counts["total"], (
        f"total mismatch: got={total}  expected={counts['total']}"
    )

    # 5. Check the dry-run file (only without a token)
    if report.gh_response and report.gh_response.get("mode") == "dry_run":
        dry_path = Path(report.gh_response["path"])
        assert dry_path.exists(), f"dry-run file was not created: {dry_path}"

    return report


if __name__ == "__main__":
    import io

    _buf = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

    def _p(text: str) -> None:
        _buf.write(text + "\n")
        _buf.flush()

    sample_arg = sys.argv[1] if len(sys.argv) > 1 else None
    expected_arg = sys.argv[2] if len(sys.argv) > 2 else None

    _p("[eval] fixtures 로드 중...")
    report = main(sample_outputs_path=sample_arg, expected_verdict_path=expected_arg)

    _p(f"\n{'='*60}")
    _p(f"  verdict          : {report.verdict}")
    _p(f"  escalation_needed: {report.escalation_needed}")
    _p(f"  critical / major / minor : "
       f"{report.summary.critical} / {report.summary.major} / {report.summary.minor}")
    if report.gh_response:
        _p(f"  gh_response mode : {report.gh_response.get('mode')}")
        if "path" in report.gh_response:
            _p(f"  dry-run file     : {report.gh_response['path']}")
    _p(f"{'='*60}")
    _p("\n✅  PASS — 모든 검증 통과")
