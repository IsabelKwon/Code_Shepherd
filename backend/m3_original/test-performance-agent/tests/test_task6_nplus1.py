"""Task 6 — N+1 detector TDD tests.

Positive cases (must be caught): 3
Negative cases (must not be caught): 8  ← must outnumber the positives (PRD §5.4)
"""
import textwrap

import pytest

from performance.nplus1 import detect


# ────────────────────────────────────────────
# Helper
# ────────────────────────────────────────────

def _write_and_detect(tmp_path, code: str):
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "f.py").write_text(textwrap.dedent(code), encoding="utf-8")
    changed = {"src/f.py": set(range(1, 100))}
    return detect(str(tmp_path), changed)


# ════════════════════════════════════════════
# Positive cases (3)
# ════════════════════════════════════════════

def test_for_loop_query_one_issue(tmp_path):
    """.query() in a for loop → 1 PERF-002 Major."""
    issues = _write_and_detect(tmp_path, """
        items = [1, 2, 3]
        for item in items:
            db.query(item)
    """)
    assert len(issues) == 1
    assert issues[0].severity == "Major"
    assert issues[0].rule_id == "PERF-002"


def test_while_loop_execute_one_issue(tmp_path):
    """.execute() in a while loop → 1."""
    issues = _write_and_detect(tmp_path, """
        while True:
            db.execute("SELECT 1")
            break
    """)
    assert len(issues) == 1
    assert issues[0].severity == "Major"


def test_nested_loop_filter_one_issue(tmp_path):
    """Nested loops + inner .filter() → exactly 1, without duplicates."""
    issues = _write_and_detect(tmp_path, """
        for x in xs:
            for y in ys:
                session.filter(y)
    """)
    assert len(issues) == 1


# ════════════════════════════════════════════
# Negative cases (8) — must not be caught
# ════════════════════════════════════════════

def test_loop_get_no_issue(tmp_path):
    """.get() in a loop → 0 (excluded from DB_CALL_NAMES)."""
    issues = _write_and_detect(tmp_path, """
        for item in items:
            obj.get(item)
    """)
    assert len(issues) == 0


def test_loop_all_no_issue(tmp_path):
    """.all() in a loop → 0 (excluded from DB_CALL_NAMES)."""
    issues = _write_and_detect(tmp_path, """
        for item in items:
            obj.all()
    """)
    assert len(issues) == 0


def test_loop_first_no_issue(tmp_path):
    """.first() in a loop → 0 (excluded from DB_CALL_NAMES)."""
    issues = _write_and_detect(tmp_path, """
        for item in items:
            obj.first()
    """)
    assert len(issues) == 0


def test_loop_count_no_issue(tmp_path):
    """.count() in a loop → 0 (excluded from DB_CALL_NAMES)."""
    issues = _write_and_detect(tmp_path, """
        for item in items:
            qs.count()
    """)
    assert len(issues) == 0


def test_query_outside_loop_no_issue(tmp_path):
    """A single .query() outside a loop → 0."""
    issues = _write_and_detect(tmp_path, """
        db.query("SELECT 1")
    """)
    assert len(issues) == 0


def test_self_query_no_issue(tmp_path):
    """`self.query()` self-reference → 0 (prevents false positives on methods inside a class)."""
    issues = _write_and_detect(tmp_path, """
        class Repo:
            def query(self, x):
                return x
            def method(self):
                for item in items:
                    self.query(item)
    """)
    assert len(issues) == 0


def test_loop_arithmetic_no_issue(tmp_path):
    """Only arithmetic in the loop → 0."""
    issues = _write_and_detect(tmp_path, """
        for i in range(10):
            x = i * 2 + 1
    """)
    assert len(issues) == 0


def test_icecream_like_no_issue(tmp_path):
    """Uses a non-DB library such as icecream → 0 (no method name clash)."""
    issues = _write_and_detect(tmp_path, """
        from icecream import ic
        for item in items:
            ic(item)
            val = item.get("key", None)
    """)
    assert len(issues) == 0
