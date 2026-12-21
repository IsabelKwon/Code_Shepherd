"""⓪ assemble_input — diff, file_paths, repo_meta → State.pr_context

Contract: contracts/README.md table ⓪. Node that does not use an LLM.
pr_context = only the diff + "full functions containing changed lines" (§9.4 input diet — no full files).

Function extraction is ported from _enclosing_function_source() in Code-Shepherd enrich/code_context.py
(verified logic selected in the D1 check, brought forward to D2 with the owner's approval).

Source of file contents: repo_meta["files_root"] (local directory that holds the changed files)
- harness: golden/pr_NNN/files, webhook (D4): checkout directory, Streamlit: may be omitted
- If it is missing or a file cannot be read, works with the diff alone (graceful degradation).
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from contracts import ReviewInput, ReviewState

_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _changed_lines_by_file(diff: str) -> dict[str, set[int]]:
    """unified diff → {file path: set of added/modified line numbers in the new file}."""
    changed: dict[str, set[int]] = {}
    current: str | None = None
    new_lineno = 0
    in_hunk = False

    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[4:].strip()
            current = None if path == "/dev/null" else path.removeprefix("b/")
            in_hunk = False
            continue
        m = _HUNK_RE.match(line)
        if m:
            new_lineno = int(m.group(1))
            in_hunk = True
            continue
        if not in_hunk or current is None:
            continue
        if line.startswith("+"):
            changed.setdefault(current, set()).add(new_lineno)
            new_lineno += 1
        elif line.startswith("-") or line.startswith("\\"):
            continue  # Old-version line / "\ No newline" — the new file's line number does not advance
        else:
            new_lineno += 1  # Context line
    return changed


def _enclosing_function_source(source: str, line: int) -> str:
    """Source of the innermost function containing the given line. Empty string if there is none.

    (Ported from Code-Shepherd enrich/code_context.py — AST = fact principle)
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return ""
    best: tuple[int, int, ast.AST] | None = None
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        start = node.lineno
        end = getattr(node, "end_lineno", start) or start
        if start <= line <= end:
            if best is None or (end - start) < (best[1] - best[0]):
                best = (start, end, node)
    if best is None:
        return ""
    return ast.get_source_segment(source, best[2]) or ""


def _function_contexts(diff: str, files_root: str) -> dict[str, list[str]]:
    """Collects the full functions containing changed lines per file (a repeated function only once)."""
    root = Path(files_root)
    contexts: dict[str, list[str]] = {}
    for rel_path, lines in _changed_lines_by_file(diff).items():
        if not rel_path.endswith(".py"):
            continue
        fp = root / rel_path
        if not fp.exists():
            continue
        try:
            source = fp.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        seen: list[str] = []
        for line in sorted(lines):
            func_src = _enclosing_function_source(source, line)
            if func_src and func_src not in seen:
                seen.append(func_src)
        if seen:
            contexts[rel_path] = seen
    return contexts


def assemble_input(state: ReviewState) -> dict:
    """Validates the input schema, then creates pr_context. Returns: {"pr_context": str}."""
    inp = ReviewInput.model_validate({
        "diff": state.get("diff"),
        "file_paths": state.get("file_paths"),
        "repo_meta": state.get("repo_meta", {}),
    })

    parts = ["## DIFF", inp.diff.rstrip()]

    files_root = inp.repo_meta.get("files_root", "")
    if files_root:
        contexts = _function_contexts(inp.diff, files_root)
        if contexts:
            parts.append("")
            parts.append("## 변경 함수 컨텍스트 (변경 줄을 포함하는 함수 전문)")
            for rel_path, funcs in contexts.items():
                parts.append(f"### {rel_path}")
                for func_src in funcs:
                    parts.append("```python")
                    parts.append(func_src.rstrip())
                    parts.append("```")

    return {"pr_context": "\n".join(parts)}
