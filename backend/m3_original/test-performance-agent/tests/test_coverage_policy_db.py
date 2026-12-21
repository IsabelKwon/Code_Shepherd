"""Policy as Data — coverage criteria come from the DB (policy_store), with a fallback if missing.

The verdict logic (coverage.py) is unchanged. Only "where the criteria come from" changes.
"""
import json
import textwrap
from pathlib import Path

import pytest

from config import conventions, policy_store


@pytest.fixture(autouse=True)
def _reset_cache():
    policy_store.reset_cache()
    yield
    policy_store.reset_cache()


# ─── 1) without a DB, the hardcoded fallback as-is ────────────────────────────
def test_coverage_rules_fallback_without_db(monkeypatch):
    monkeypatch.setattr(policy_store, "get_params", lambda k: None)
    rules = conventions.coverage_rules()
    assert rules == conventions.COVERAGE_RULES          # Hardcoded fallback
    assert conventions.threshold_for("src/payment/x.py") == 0.90


# ─── 2) with a DB policy, judges by its values (criteria change without code edits) ─
def test_coverage_rules_from_db(monkeypatch):
    db_rules = {"default": 0.85, "payment": 0.95, "legacy": 0.60}
    monkeypatch.setattr(policy_store, "get_params",
                        lambda k: db_rules if k == "coverage" else None)
    rules = conventions.coverage_rules()
    assert rules["default"] == 0.85
    assert conventions.threshold_for("src/payment/billing.py") == 0.95   # DB value
    assert conventions.threshold_for("src/legacy/old.py") == 0.60
    assert conventions.threshold_for("src/util/x.py") == 0.85            # default


# ─── 3) no 'default' in the DB params → broken data → fallback (safe) ─────────
def test_coverage_rules_ignores_invalid_db(monkeypatch):
    monkeypatch.setattr(policy_store, "get_params", lambda k: {"payment": 0.99})
    rules = conventions.coverage_rules()
    assert rules == conventions.COVERAGE_RULES          # No default → fallback


# ─── 4) measure() judges by the DB criteria (end-to-end, mocked DB) ───────────
def _write_cov(tmp_path, file_pct: float):
    cov = {
        "meta": {"branch_coverage": False},
        "totals": {"num_statements": 100, "percent_covered": file_pct},
        "files": {"src/util/x.py": {"summary": {"num_statements": 100,
                                                "percent_covered": file_pct}}},
    }
    (tmp_path / "coverage.json").write_text(json.dumps(cov), encoding="utf-8")


def test_measure_uses_db_default_threshold(tmp_path, monkeypatch):
    # With DB default=0.50, 60% passes (no issue). With the hardcoded 0.80 there would have been an issue.
    monkeypatch.setattr(policy_store, "get_params",
                        lambda k: {"default": 0.50} if k == "coverage" else None)
    _write_cov(tmp_path, 60.0)
    from test_verification.coverage import measure
    issues, metrics = measure(str(tmp_path))
    assert metrics["coverage_line"] == 0.60
    assert issues == []        # 60% >= DB criterion 50% → no issue
