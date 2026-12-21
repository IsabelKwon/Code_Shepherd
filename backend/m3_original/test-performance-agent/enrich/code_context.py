"""Generates one-line function descriptions — Issue.code_context (requested by Dev4).

Extracts the source of the function an issue points to (AST = fact), asks the LLM (Gemini) for a one-line
description and fills issue.code_context. Hallucination prevention: description only, never part of the verdict.

- Dormant without an API key (GOOGLE_API_KEY): code_context stays empty.
- The output contract (AgentOutput) does not change — only the optional Issue field code_context is filled.
- Several issues in the same function call the LLM only once (cache).
- In tests, inject describe or monkeypatch _has_llm_key/describe_function.
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

from contracts import Issue
from harness import instrument


def _has_llm_key() -> bool:
    return bool(os.getenv("GOOGLE_API_KEY"))


@instrument("code_context_llm", "llm")
def describe_function(func_source: str) -> str:
    """Gives the function source to the LLM (Gemini 2.5 Flash) and gets a one-line description.

    Empty string without a key or on failure (safe). Tests mock this function.
    """
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        return ""
    try:
        import json  # noqa: PLC0415
        import google.generativeai as genai  # noqa: PLC0415
        from config.settings import LLM_MODEL  # noqa: PLC0415

        genai.configure(api_key=api_key)
        model = genai.GenerativeModel(
            LLM_MODEL,
            generation_config={"response_mime_type": "application/json"},
        )
        prompt = (
            "다음 파이썬 함수가 무엇을 하는지 한국어 한 문장으로 짧게 설명하세요. "
            '예: "장바구니 항목을 불러오는 함수". '
            '추측·평가는 하지 말고 코드가 하는 일만. JSON으로만: {"description": "..."}\n\n'
            f"함수:\n{func_source}"
        )
        resp = model.generate_content(prompt)
        data = json.loads(resp.text)
        return str(data.get("description", "")).strip()
    except Exception:
        return ""


def _enclosing_function_source(source: str, line: int) -> str:
    """Source of the innermost function containing the given line. Empty string if there is none."""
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


def augment_issues(issues: list[Issue], repo_path: str, describe=None) -> None:
    """Extracts the function each issue points to and fills code_snippet and code_context (modified in place).

    - code_snippet = full function source (AST = fact). Always filled, even without an LLM key.
    - code_context = one-line LLM description of the function. Filled only with a key (empty otherwise).
    describe can be injected (for tests); if not, the module's describe_function is used.
    If the function is not found, both stay empty. The same function is described only once (cache).
    """
    has_key = _has_llm_key()
    if describe is None:
        describe = describe_function
    repo = Path(repo_path)
    cache: dict[str, str] = {}
    for issue in issues:
        if issue.line is None or not issue.file:
            continue
        try:
            source = (repo / issue.file).read_text(encoding="utf-8")
        except OSError:
            continue
        func_source = _enclosing_function_source(source, issue.line)
        if not func_source:
            continue
        issue.code_snippet = func_source       # AST = fact, always filled even without a key
        if has_key:                            # The LLM description needs a key
            if func_source not in cache:
                cache[func_source] = describe(func_source)
            issue.code_context = cache[func_source]
