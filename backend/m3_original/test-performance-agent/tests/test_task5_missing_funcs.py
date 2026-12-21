"""Task 5 — test_verification/missing_funcs.py TDD tests.

Positive/negative cases + ★ must include the def-line trap (PRD §5.4).
"""
import json
from pathlib import Path

import pytest

SAMPLE_REPO = Path(__file__).parent / "fixtures" / "sample_repo"


# ── positive cases ─────────────────────────────────────────────────────────

def test_both_func_bodies_executed_zero_issues(tmp_path):
    """Both function bodies ran → 0 issue."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "foo.py").write_text(
        "def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return a - b\n",
        encoding="utf-8",
    )
    # Both the def lines (1, 4) and body lines (2, 5) ran
    cov = {
        "files": {"src/foo.py": {"executed_lines": [1, 2, 4, 5]}},
        "totals": {"num_statements": 4, "percent_covered": 100.0},
    }
    (tmp_path / "coverage.json").write_text(json.dumps(cov), encoding="utf-8")

    from test_verification.missing_funcs import detect
    issues = detect(str(tmp_path), {"src/foo.py": {1, 2, 4, 5}})
    assert issues == []


def test_one_func_body_not_executed_one_issue(tmp_path):
    """One function body did not run → 1 issue (only that function)."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "foo.py").write_text(
        "def add(a, b):\n    return a + b\n\ndef sub(a, b):\n    return a - b\n",
        encoding="utf-8",
    )
    # add body line 2 ran; sub body line 5 did not
    cov = {
        "files": {"src/foo.py": {"executed_lines": [1, 2, 4]}},
        "totals": {"num_statements": 4, "percent_covered": 75.0},
    }
    (tmp_path / "coverage.json").write_text(json.dumps(cov), encoding="utf-8")

    from test_verification.missing_funcs import detect
    issues = detect(str(tmp_path), {"src/foo.py": {1, 2, 4, 5}})
    assert len(issues) == 1
    assert issues[0].rule_id == "TEST-004"
    assert issues[0].severity == "Minor"
    assert "sub" in issues[0].message


# ── ★ def-line trap case ───────────────────────────────────────────────────

def test_def_line_only_both_funcs_flagged(tmp_path):
    """★ Only the def lines ran, not the bodies → both must be caught.

    naive implementation: counts as covered if the def line is in executed_lines → 0 issues (bug!)
    correct implementation: uses the intersection of body lines and executed_lines → 2 issues
    """
    src = tmp_path / "src"
    src.mkdir()
    (src / "foo.py").write_text(
        "def foo():\n    return 1\n\ndef bar():\n    return 2\n",
        encoding="utf-8",
    )
    # def lines (1, 4) ran, body lines (2, 5) did not — trap case
    cov = {
        "files": {"src/foo.py": {"executed_lines": [1, 4]}},
        "totals": {"num_statements": 4, "percent_covered": 50.0},
    }
    (tmp_path / "coverage.json").write_text(json.dumps(cov), encoding="utf-8")

    from test_verification.missing_funcs import detect
    issues = detect(str(tmp_path), {"src/foo.py": {1, 2, 4, 5}})
    assert len(issues) == 2, (
        f"def-line trap not handled — naive=0 issues, correct implementation=2 issues: {issues}"
    )
    messages = [i.message for i in issues]
    assert any("foo" in m for m in messages)
    assert any("bar" in m for m in messages)


# ── negative cases (PRD §5.4) ──────────────────────────────────────────────

def test_no_coverage_json_graceful(tmp_path):
    """No coverage.json → graceful 0 (empty list without an exception)."""
    from test_verification.missing_funcs import detect
    issues = detect(str(tmp_path), {"src/foo.py": {1, 2, 3}})
    assert issues == []
