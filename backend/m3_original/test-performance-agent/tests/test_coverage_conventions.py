"""R4 — TDD tests for coverage.py × in-house criteria (conventions).

Design intent (RAG design doc §5ⓐ): detect the module of a changed file and apply the in-house coverage criterion.
- only modules stricter than the default (80%), such as payment/auth, are additionally judged per file (avoids duplicates)
- without changed, the existing whole-aggregate behavior stays the same (backward compatible)
"""
import json


def _write_cov(tmp_path, files: dict, totals_pct: float):
    cov = {
        "meta": {"format": 3, "branch_coverage": False},
        "files": files,
        "totals": {
            "covered_lines": int(totals_pct),
            "num_statements": 100,
            "percent_covered": totals_pct,
        },
    }
    (tmp_path / "coverage.json").write_text(json.dumps(cov), encoding="utf-8")


def _payment_file(pct: float):
    return {"executed_lines": [],
            "summary": {"num_statements": 20, "percent_covered": pct}}


def test_payment_file_below_90_flagged(tmp_path):
    """payment file at 85% (< in-house 90%) → 1 per-file TEST-001 (no overall issue at 90%)."""
    _write_cov(tmp_path, {"src/payment/billing.py": _payment_file(85.0)}, totals_pct=90.0)
    from test_verification.coverage import measure
    issues, _ = measure(str(tmp_path), {"src/payment/billing.py": {1, 2}})
    assert len(issues) == 1
    i = issues[0]
    assert i.rule_id == "TEST-001"
    assert i.file == "src/payment/billing.py"
    assert i.keyword == "커버리지 미충족"
    assert "85.0%" in i.message
    assert "90%" in i.message


def test_payment_file_at_95_not_flagged(tmp_path):
    """payment file at 95% (≥ 90%) → no issue."""
    _write_cov(tmp_path, {"src/payment/billing.py": _payment_file(95.0)}, totals_pct=95.0)
    from test_verification.coverage import measure
    issues, _ = measure(str(tmp_path), {"src/payment/billing.py": {1}})
    assert issues == []


def test_default_module_not_individually_flagged(tmp_path):
    """Regular files (default module) are not judged per file (the overall aggregate covers them → avoids duplicates)."""
    _write_cov(tmp_path, {"src/cart.py": _payment_file(50.0)}, totals_pct=90.0)
    from test_verification.coverage import measure
    issues, _ = measure(str(tmp_path), {"src/cart.py": {1}})
    assert issues == []


def test_backward_compatible_without_changed(tmp_path):
    """Without changed → no per-file verdict (existing behavior preserved)."""
    _write_cov(tmp_path, {"src/payment/billing.py": _payment_file(85.0)}, totals_pct=90.0)
    from test_verification.coverage import measure
    issues, _ = measure(str(tmp_path))   # No changed
    assert issues == []


def test_whole_repo_and_payment_both_reported(tmp_path):
    """Overall below 80% + payment below 90% → two issues (1 overall + 1 per file)."""
    _write_cov(tmp_path, {"src/payment/billing.py": _payment_file(85.0)}, totals_pct=50.0)
    from test_verification.coverage import measure
    issues, _ = measure(str(tmp_path), {"src/payment/billing.py": {1}})
    files = {i.file for i in issues}
    assert "(전체)" in files
    assert "src/payment/billing.py" in files
    assert len(issues) == 2
