"""Task 8 — filter/diff_filter TDD tests.

Positive cases:
  - parse_diff: extracts only + lines
  - filter: file=="(전체)" / line==None always kept
  - filter: line in the diff → kept
  - filter: 1-hop function expansion → kept
Negative cases:
  - parse_diff: ignores - lines
  - filter: file outside the diff → drop
  - filter: line in another function outside the diff → drop
"""
import textwrap

import pytest

from contracts import Issue
from filter.diff_filter import filter_issues, parse_diff


# ══════════════════════════════════════════
# parse_diff
# ══════════════════════════════════════════


def test_parse_diff_added_lines():
    """Only `+` lines are added to changed."""
    diff = textwrap.dedent("""\
        diff --git a/src/foo.py b/src/foo.py
        new file mode 100644
        --- /dev/null
        +++ b/src/foo.py
        @@ -0,0 +1,3 @@
        +line1
        +line2
        +line3
    """)
    changed = parse_diff(diff)
    assert "src/foo.py" in changed
    assert changed["src/foo.py"] == {1, 2, 3}


def test_parse_diff_minus_lines_not_added():
    """`-` lines do not go into changed."""
    diff = textwrap.dedent("""\
        diff --git a/src/foo.py b/src/foo.py
        --- a/src/foo.py
        +++ b/src/foo.py
        @@ -1,2 +1,1 @@
        -removed_line
         context_line
    """)
    changed = parse_diff(diff)
    assert changed.get("src/foo.py", set()) == set()


# ══════════════════════════════════════════
# filter_issues
# ══════════════════════════════════════════


def test_filter_global_file_issue_always_kept():
    """file == '(전체)' → always kept."""
    issue = Issue(
        severity="Major", file="(전체)", line=None, message="cov", rule_id="TEST-001"
    )
    result = filter_issues([issue], changed={}, repo_path=".")
    assert result == [issue]


def test_filter_none_line_always_kept():
    """line == None → always kept (even if the file is outside the diff)."""
    issue = Issue(
        severity="Major", file="src/posts.py", line=None, message="cov", rule_id="TEST-001"
    )
    result = filter_issues([issue], changed={}, repo_path=".")
    assert result == [issue]


def test_filter_outside_diff_dropped():
    """Issue in a file that is not in the diff → drop."""
    issue = Issue(
        severity="Major",
        file="src/old_utils.py",
        line=7,
        message="N+1",
        rule_id="PERF-002",
    )
    result = filter_issues([issue], changed={"src/posts.py": {1, 2, 3}}, repo_path=".")
    assert result == []


def test_filter_direct_diff_line_kept(tmp_path):
    """Issue exactly on a diff line → kept."""
    src = tmp_path / "src" / "foo.py"
    src.parent.mkdir()
    src.write_text("x = 1\ny = 2\nz = 3\n", encoding="utf-8")

    issue = Issue(
        severity="Minor", file="src/foo.py", line=2, message="...", rule_id="PERF-001"
    )
    result = filter_issues([issue], changed={"src/foo.py": {2}}, repo_path=str(tmp_path))
    assert result == [issue]


def test_filter_1hop_function_range_kept(tmp_path):
    """Issue in the same function as a diff line → kept through the 1-hop expansion."""
    src = tmp_path / "src" / "foo.py"
    src.parent.mkdir()
    src.write_text(
        textwrap.dedent("""\
            def foo():
                x = 1
                y = 2
                return x + y
            def bar():
                z = 3
        """),
        encoding="utf-8",
    )
    # changed: line 2 (x=1 in foo) — the issue is on line 3 (y=2, same function, not in the diff)
    issue = Issue(
        severity="Minor", file="src/foo.py", line=3, message="...", rule_id="PERF-001"
    )
    result = filter_issues(
        [issue], changed={"src/foo.py": {2}}, repo_path=str(tmp_path)
    )
    assert result == [issue], "issues in the same function must be kept as 1-hop"


def test_filter_different_function_dropped(tmp_path):
    """Issue in a different function from the diff line → drop."""
    src = tmp_path / "src" / "foo.py"
    src.parent.mkdir()
    src.write_text(
        textwrap.dedent("""\
            def foo():
                x = 1
                y = 2
                return x + y
            def bar():
                z = 3
        """),
        encoding="utf-8",
    )
    # changed: line 2 (x=1 in foo) — the issue is on line 6 (inside bar, a different function)
    issue = Issue(
        severity="Minor", file="src/foo.py", line=6, message="...", rule_id="PERF-001"
    )
    result = filter_issues(
        [issue], changed={"src/foo.py": {2}}, repo_path=str(tmp_path)
    )
    assert result == [], "issues in other functions must be dropped"
