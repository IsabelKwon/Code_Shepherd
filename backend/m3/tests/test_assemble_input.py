"""⓪ assemble_input unit tests — contract criteria (contracts/README.md table ⓪) + §9.4 input diet.

Brief criterion: "sample payload → passes schema validation".
Extra criterion (brought forward to D2): extract only full functions containing changed lines as context (no full files).
"""
from __future__ import annotations

import textwrap
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.nodes.assemble_input import _changed_lines_by_file, assemble_input

SAMPLE_PY = textwrap.dedent("""\
    import os


    def other_fn():
        return 1


    def target_fn(a, b):
        x = a + b
        y = x * 2
        return y
""")

DIFF_ONE_LINE_IN_TARGET = textwrap.dedent("""\
    diff --git a/src/sample.py b/src/sample.py
    --- a/src/sample.py
    +++ b/src/sample.py
    @@ -7,4 +7,5 @@

     def target_fn(a, b):
         x = a + b
    +    y = x * 2
         return y
""")


def _files_root(tmp_path: Path) -> str:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "sample.py").write_text(SAMPLE_PY, encoding="utf-8")
    return str(tmp_path)


def test_sample_payload_passes_schema_and_includes_diff():
    out = assemble_input({"diff": DIFF_ONE_LINE_IN_TARGET, "file_paths": ["src/sample.py"], "repo_meta": {}})
    assert "pr_context" in out
    assert DIFF_ONE_LINE_IN_TARGET.strip() in out["pr_context"]


def test_invalid_payload_rejected():
    with pytest.raises(ValidationError):
        assemble_input({"file_paths": ["x.py"], "repo_meta": {}})  # diff missing


def test_changed_lines_parser():
    changed = _changed_lines_by_file(DIFF_ONE_LINE_IN_TARGET)
    assert changed == {"src/sample.py": {10}}


def test_function_context_extracted_only_for_changed_function(tmp_path):
    root = _files_root(tmp_path)
    out = assemble_input({
        "diff": DIFF_ONE_LINE_IN_TARGET,
        "file_paths": ["src/sample.py"],
        "repo_meta": {"files_root": root},
    })
    ctx = out["pr_context"]
    assert "def target_fn(a, b):" in ctx          # Functions with changed lines are included in full
    assert "def other_fn" not in ctx              # Functions without changes are excluded (input diet)


def test_module_level_change_has_no_function_context(tmp_path):
    root = _files_root(tmp_path)
    diff = textwrap.dedent("""\
        diff --git a/src/sample.py b/src/sample.py
        --- a/src/sample.py
        +++ b/src/sample.py
        @@ -1,1 +1,2 @@
         import os
        +import sys
    """)
    out = assemble_input({"diff": diff, "file_paths": ["src/sample.py"], "repo_meta": {"files_root": root}})
    assert "함수 컨텍스트" not in out["pr_context"]   # Change outside a function → no context section


def test_without_files_root_returns_diff_only():
    out = assemble_input({"diff": DIFF_ONE_LINE_IN_TARGET, "file_paths": ["src/sample.py"], "repo_meta": {}})
    assert "함수 컨텍스트" not in out["pr_context"]


def test_same_function_changed_twice_included_once(tmp_path):
    root = _files_root(tmp_path)
    diff = textwrap.dedent("""\
        diff --git a/src/sample.py b/src/sample.py
        --- a/src/sample.py
        +++ b/src/sample.py
        @@ -8,3 +8,5 @@
         def target_fn(a, b):
             x = a + b
        +    y = x * 2
        +    z = y + 1
             return y
    """)
    out = assemble_input({"diff": diff, "file_paths": ["src/sample.py"], "repo_meta": {"files_root": root}})
    # Even if 2 lines change in the same function, its full text appears only once in the function context section
    section = out["pr_context"].split("## 변경 함수 컨텍스트")[1]
    assert section.count("def target_fn(a, b):") == 1
