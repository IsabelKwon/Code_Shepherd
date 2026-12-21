"""Diff intersection filter (PRD §3 principle ③, §7.3).

parse_diff  : unified diff → {rel_path: set[new_line_numbers]}
filter_issues: issue list × changed → only passes the functions the new hire changed

Filter rules (PRD §7.3 flowchart):
1. file == "(전체)" or line is None    → always keep
2. file is not in the diff             → drop
3. line is a diff line or within a 1-hop function range → keep, otherwise drop
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from contracts import Issue


# ──────────────────────────────────────────
# parse_diff
# ──────────────────────────────────────────

def parse_diff(pr_diff: str) -> dict[str, set[int]]:
    """Parses a unified diff → returns the set of added line numbers per new file."""
    changed: dict[str, set[int]] = {}
    current_file: str | None = None
    new_line = 0

    for raw in pr_diff.splitlines():
        # New file target (b/path)
        if raw.startswith("+++ b/"):
            current_file = raw[6:]
            changed.setdefault(current_file, set())
            new_line = 0
        elif raw.startswith("+++ "):
            current_file = None  # Deleted file such as /dev/null
        # Hunk header @@ -old +new @@
        elif raw.startswith("@@ ") and current_file is not None:
            m = re.match(r"@@ -\S+ \+(\d+)", raw)
            if m:
                new_line = int(m.group(1))
        # Added line (+, excluding the +++ header)
        elif (
            current_file is not None
            and raw.startswith("+")
            and not raw.startswith("+++")
        ):
            changed[current_file].add(new_line)
            new_line += 1
        # Deleted line (-, excluding the --- header) — new_line unchanged
        elif (
            current_file is not None
            and raw.startswith("-")
            and not raw.startswith("---")
        ):
            pass
        # Context line (starts with a space)
        elif current_file is not None and raw.startswith(" "):
            new_line += 1

    return changed


# ──────────────────────────────────────────
# 1-hop function range expansion
# ──────────────────────────────────────────

def _function_ranges(source: str) -> list[tuple[int, int]]:
    """Returns the (start_line, end_line) list of every function in the file using the AST."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    return [
        (node.lineno, node.end_lineno or node.lineno)
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    ]


def _expand_1hop(repo_path: str, changed: dict[str, set[int]]) -> dict[str, set[int]]:
    """Expands to include the whole function that the changed lines belong to."""
    expanded: dict[str, set[int]] = {f: set(lines) for f, lines in changed.items()}
    repo = Path(repo_path)

    for rel_path, lines in changed.items():
        if not rel_path.endswith(".py"):
            continue
        src_file = repo / rel_path
        if not src_file.exists():
            continue
        try:
            source = src_file.read_text(encoding="utf-8")
        except OSError:
            continue

        for start, end in _function_ranges(source):
            func_lines = set(range(start, end + 1))
            if func_lines & lines:  # If a function contains changed lines, include the whole function
                expanded[rel_path] |= func_lines

    return expanded


# ──────────────────────────────────────────
# filter_issues
# ──────────────────────────────────────────

def filter_issues(
    issues: list[Issue],
    changed: dict[str, set[int]],
    repo_path: str,
) -> list[Issue]:
    """Applies the PRD §7.3 filter rules.

    1. file == '(전체)' or line is None → keep
    2. file is not in the diff → drop
    3. line is within the 1-hop expanded range → keep, otherwise drop
    """
    # Normalize path separators (Windows \\ → /)
    norm_changed = {k.replace("\\", "/"): v for k, v in changed.items()}
    expanded = _expand_1hop(repo_path, norm_changed)

    result: list[Issue] = []
    for issue in issues:
        if issue.file == "(전체)" or issue.line is None:
            result.append(issue)
            continue

        norm_file = issue.file.replace("\\", "/")
        if norm_file not in expanded:
            continue  # drop: file outside the diff

        if issue.line in expanded[norm_file]:
            result.append(issue)
        # else: drop

    return result
