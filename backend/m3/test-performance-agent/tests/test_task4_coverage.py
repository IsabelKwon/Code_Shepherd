"""Task 4 — test_verification/coverage.py TDD tests.

Includes positive cases + PRD §5.4 negative cases + the def-line trap.
"""
import json
from pathlib import Path

import pytest

SAMPLE_REPO = Path(__file__).parent / "fixtures" / "sample_repo"


# ── positive cases ─────────────────────────────────────────────────────────

def test_line_20pct_produces_major_issue():
    """Line 20% → 1 TEST-001 Major issue."""
    from test_verification.coverage import measure
    issues, metrics = measure(str(SAMPLE_REPO))
    assert len(issues) == 1
    assert issues[0].rule_id == "TEST-001"
    assert issues[0].severity == "Major"


def test_line_20pct_metric_correct():
    """Line 20% → metrics['coverage_line'] ≈ 0.20."""
    from test_verification.coverage import measure
    _, metrics = measure(str(SAMPLE_REPO))
    assert metrics is not None
    assert abs(metrics["coverage_line"] - 0.20) < 0.01


def test_line_90pct_no_issue(tmp_path):
    """Line 90% → 0 issues (metrics only)."""
    cov = {
        "meta": {"format": 3, "branch_coverage": False},
        "files": {},
        "totals": {
            "covered_lines": 90,
            "num_statements": 100,
            "percent_covered": 90.0,
        },
    }
    (tmp_path / "coverage.json").write_text(json.dumps(cov), encoding="utf-8")
    from test_verification.coverage import measure
    issues, metrics = measure(str(tmp_path))
    assert issues == []
    assert metrics is not None
    assert abs(metrics["coverage_line"] - 0.90) < 0.01


def test_branch_data_produces_coverage_branch(tmp_path):
    """With branch data → metrics includes the 'coverage_branch' key."""
    cov = {
        "meta": {"format": 3, "branch_coverage": True},
        "files": {},
        "totals": {
            "covered_lines": 80,
            "num_statements": 100,
            "percent_covered": 80.0,
            "covered_branches": 40,
            "num_branches": 50,
        },
    }
    (tmp_path / "coverage.json").write_text(json.dumps(cov), encoding="utf-8")
    from test_verification.coverage import measure
    _, metrics = measure(str(tmp_path))
    assert metrics is not None
    assert "coverage_branch" in metrics
    assert abs(metrics["coverage_branch"] - 0.8) < 0.01


# ── negative cases (PRD §5.4) ──────────────────────────────────────────────

def test_no_coverage_json_returns_empty(tmp_path):
    """No coverage.json → ([], None) — honesty principle."""
    from test_verification.coverage import measure
    issues, metrics = measure(str(tmp_path))
    assert issues == []
    assert metrics is None


def test_num_statements_zero_returns_none(tmp_path):
    """num_statements=0 → metrics=None (no NaN/ZeroDivision)."""
    cov = {
        "meta": {"format": 3, "branch_coverage": False},
        "files": {},
        "totals": {
            "covered_lines": 0,
            "num_statements": 0,
            "percent_covered": 0.0,
        },
    }
    (tmp_path / "coverage.json").write_text(json.dumps(cov), encoding="utf-8")
    from test_verification.coverage import measure
    issues, metrics = measure(str(tmp_path))
    assert issues == []
    assert metrics is None


def test_no_branch_data_excludes_coverage_branch_key(tmp_path):
    """Without branch data, leaves out the 'coverage_branch' key itself (not null)."""
    cov = {
        "meta": {"format": 3, "branch_coverage": False},
        "files": {},
        "totals": {
            "covered_lines": 80,
            "num_statements": 100,
            "percent_covered": 80.0,
        },
    }
    (tmp_path / "coverage.json").write_text(json.dumps(cov), encoding="utf-8")
    from test_verification.coverage import measure
    _, metrics = measure(str(tmp_path))
    assert metrics is not None
    assert "coverage_branch" not in metrics


# ── def-line trap cases ─────────────────────────────────────────────────────

def test_func_coverage_def_line_trap():
    """If only the def line ran, the function must not be counted as covered.

    Execution trace of sample_repo/src/posts.py:
      executed_lines = [4, 12, 13, 16]
      - get_posts   def=4  body=5~9  → body not run → uncovered
      - calc_discount def=12 body=13  → body run     → covered
      - find_dups   def=16 body=17~22 → body not run → uncovered

    The naive way (def-line check) gives 3/3=1.0 → bug.
    The correct implementation gives 1/total ≈ 0.25–0.34 (< 0.5).
    """
    from test_verification.coverage import measure
    _, metrics = measure(str(SAMPLE_REPO))
    assert metrics is not None
    func_cov = metrics.get("coverage_func")
    assert func_cov is not None, "no coverage_func key in metrics"
    assert func_cov < 0.5, (
        f"def-line trap not handled: coverage_func={func_cov} (expected < 0.5)"
    )
