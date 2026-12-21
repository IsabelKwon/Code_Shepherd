"""Policy as Data — complexity criteria come from the DB (policy_store), with a fallback if missing.

The verdict logic (complexity.py) is unchanged. Only "where the criteria come from" changes. (Same pattern as coverage)
"""
import textwrap

import pytest

from config import conventions, policy_store


@pytest.fixture(autouse=True)
def _reset_cache():
    policy_store.reset_cache()
    yield
    policy_store.reset_cache()


# ─── 1) without a DB, the hardcoded fallback as-is ────────────────────────────
def test_complexity_rules_fallback_without_db(monkeypatch):
    monkeypatch.setattr(policy_store, "get_params", lambda k: None)
    rules = conventions.complexity_rules()
    assert rules == conventions.COMPLEXITY_RULES
    assert rules["minor_depth"] == 2
    assert rules["major_depth"] == 3


# ─── 2) with a DB policy, uses its values (criteria change without code edits) ─
def test_complexity_rules_from_db(monkeypatch):
    db_rules = {"minor_depth": 1, "major_depth": 2}
    monkeypatch.setattr(policy_store, "get_params",
                        lambda k: db_rules if k == "complexity" else None)
    rules = conventions.complexity_rules()
    assert rules["minor_depth"] == 1
    assert rules["major_depth"] == 2


# ─── 3) a missing key in the DB params → broken data → fallback (safe) ────────
def test_complexity_rules_ignores_invalid_db(monkeypatch):
    monkeypatch.setattr(policy_store, "get_params", lambda k: {"minor_depth": 1})
    rules = conventions.complexity_rules()
    assert rules == conventions.COMPLEXITY_RULES        # No major_depth → fallback


# ─── 4) detect() judges by the DB criteria (end-to-end, mocked DB) ────────────
def _write(tmp_path, code: str):
    src = tmp_path / "src"
    src.mkdir()
    (src / "f.py").write_text(textwrap.dedent(code), encoding="utf-8")
    return str(tmp_path), {"src/f.py": set(range(1, 100))}


def test_detect_uses_db_thresholds(tmp_path, monkeypatch):
    # If the DB lowers major_depth to 2, a doubly nested loop is reported as Major
    # (with the fallback, major_depth=3, so 2 levels would have been Minor)
    db_rules = {"minor_depth": 1, "major_depth": 2}
    monkeypatch.setattr(policy_store, "get_params",
                        lambda k: db_rules if k == "complexity" else None)
    from performance.complexity import detect
    repo, changed = _write(tmp_path, """
        for x in xs:
            for y in ys:
                z = x + y
    """)
    issues = detect(repo, changed)
    assert len(issues) == 1
    assert issues[0].severity == "Major"        # DB criterion (major=2) → Major
    assert issues[0].rule_id == "PERF-001"


def test_detect_fallback_default(tmp_path, monkeypatch):
    # Without the DB, fallback (minor=2, major=3) → 2 nested levels are Minor
    monkeypatch.setattr(policy_store, "get_params", lambda k: None)
    from performance.complexity import detect
    repo, changed = _write(tmp_path, """
        for x in xs:
            for y in ys:
                z = x + y
    """)
    issues = detect(repo, changed)
    assert len(issues) == 1
    assert issues[0].severity == "Minor"        # fallback(major=3) → Minor
