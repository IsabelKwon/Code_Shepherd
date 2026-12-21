"""Task 7 — time complexity detector TDD tests.

depth 2 → Minor (O(n²))
depth 3 → Major (O(n³))
comprehension → counts as a single loop (0)
"""
import textwrap

import pytest

from performance.complexity import detect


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
# Negative cases — must have no issues (4)
# ════════════════════════════════════════════

def test_no_loops_zero_issues(tmp_path):
    """No loop → 0."""
    issues = _write_and_detect(tmp_path, """
        def foo(x):
            return x + 1
    """)
    assert len(issues) == 0


def test_single_loop_zero_issues(tmp_path):
    """Single loop → 0 (O(n))."""
    issues = _write_and_detect(tmp_path, """
        def foo(xs):
            for x in xs:
                print(x)
    """)
    assert len(issues) == 0


def test_adjacent_loops_zero_issues(tmp_path):
    """2 adjacent, non-nested loops → 0 (not nested)."""
    issues = _write_and_detect(tmp_path, """
        def foo(xs, ys):
            for x in xs:
                print(x)
            for y in ys:
                print(y)
    """)
    assert len(issues) == 0


def test_list_comprehension_zero_issues(tmp_path):
    """list comprehension → counts as a single loop → 0."""
    issues = _write_and_detect(tmp_path, """
        def foo(xs):
            return [x * 2 for x in xs]
    """)
    assert len(issues) == 0


# ════════════════════════════════════════════
# Positive cases — must have issues (2)
# ════════════════════════════════════════════

def test_double_nested_loop_minor(tmp_path):
    """Doubly nested → 1 PERF-001 Minor (O(n²))."""
    issues = _write_and_detect(tmp_path, """
        def foo(xs, ys):
            for x in xs:
                for y in ys:
                    print(x, y)
    """)
    assert len(issues) == 1
    assert issues[0].severity == "Minor"
    assert issues[0].rule_id == "PERF-001"


def test_triple_nested_loop_major(tmp_path):
    """Triply nested → 1 PERF-001 Major (O(n³))."""
    issues = _write_and_detect(tmp_path, """
        def foo(xs, ys, zs):
            for x in xs:
                for y in ys:
                    for z in zs:
                        print(x, y, z)
    """)
    assert len(issues) == 1
    assert issues[0].severity == "Major"
    assert issues[0].rule_id == "PERF-001"
