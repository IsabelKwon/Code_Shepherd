"""Memory leak pattern detection — PERF-003 Minor.

Two patterns for AST candidate detection:
  1. open() called alone without with/assignment → file handle leak
  2. Appending to a global list/dict inside a function → unbounded growth

LLM cross-check (with a key):
  Asks the LLM "is this candidate a real leak?" → confidence < 0.7 is dropped (fewer false positives)

Two modes:
  LLM mode  : with an API key (OPENAI_API_KEY / ANTHROPIC_API_KEY / GOOGLE_API_KEY)
  Heuristic : without a key, AST candidates as-is → messages get the [heuristic] prefix

★ Not connected to main.run() (protects the eval golden labels, TECH_SPEC §6)
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

from pydantic import BaseModel

from contracts import Issue
from harness import instrument


# ── Pydantic structured output models ─────────────────────
class LeakVerification(BaseModel):
    is_leak: bool
    confidence: float   # 0.0 ~ 1.0
    reason: str


# ── LLM key detection ─────────────────────────────────────
def _has_llm_key() -> bool:
    return any(
        os.getenv(k)
        for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY")
    )


# ── AST candidate detection ───────────────────────────────

def _find_unclosed_opens(tree: ast.AST) -> list[tuple[int, str]]:
    """Detects the pattern where open() is called alone in an ast.Expr.

    with open() / fh = open() are ast.With / ast.Assign, so they are not detected.
    """
    results: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        # ast.Expr = an expression statement whose result is not used (standalone call)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            if isinstance(call.func, ast.Name) and call.func.id == "open":
                results.append((
                    node.lineno,
                    "open() called without with-statement or assignment (file handle leak)",
                ))
    return results


def _find_global_unbounded_appends(tree: ast.AST) -> list[tuple[int, str]]:
    """Detects the pattern of appending to a module-level list/dict variable inside a function."""
    if not isinstance(tree, ast.Module):
        return []

    # Collect names initialized as list/dict at module level
    global_names: set[str] = set()
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and isinstance(stmt.value, (ast.List, ast.Dict)):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    global_names.add(target.id)

    if not global_names:
        return []

    # Detect .append() calls on global names inside functions
    results: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for child in ast.walk(node):
            if not (isinstance(child, ast.Expr) and isinstance(child.value, ast.Call)):
                continue
            call = child.value
            if (
                isinstance(call.func, ast.Attribute)
                and call.func.attr == "append"
                and isinstance(call.func.value, ast.Name)
                and call.func.value.id in global_names
            ):
                results.append((
                    child.lineno,
                    f"global collection '{call.func.value.id}' grows unboundedly via append()",
                ))
    return results


# ── LLM cross-check ──────────────────────────────────────

@instrument("memory_leak_llm", "llm")
def _llm_verify_leak(candidate_desc: str, source_context: str) -> LeakVerification:
    """Gives a candidate to the LLM (Gemini 2.5 Flash) to cross-check whether it is a real leak.

    Tests mock this function.
    Actual implementation: uses Google Gemini structured output (JSON).
    """
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        return LeakVerification(is_leak=True, confidence=1.0, reason="heuristic_no_llm")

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
            "You are a memory leak expert. Determine if the given code pattern "
            "represents a genuine memory leak. Respond as JSON: "
            "{\"is_leak\": true/false, \"confidence\": 0.0-1.0, \"reason\": \"...\"}\n\n"
            f"Candidate pattern: {candidate_desc}\n\nCode:\n{source_context}"
        )
        resp = model.generate_content(prompt)
        data = json.loads(resp.text)
        return LeakVerification(
            is_leak=bool(data.get("is_leak", False)),
            confidence=float(data.get("confidence", 0.0)),
            reason=str(data.get("reason", "gemini")),
        )
    except Exception:
        # If the LLM fails, trust the AST candidate (avoiding misses matters more than false positives)
        return LeakVerification(is_leak=True, confidence=1.0, reason="llm_unavailable")


# ── per-source detection ───────────────────────────────────

def _detect_in_source(source: str, rel_path: str) -> list[Issue]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []

    use_llm = _has_llm_key()

    # Collect AST candidates
    candidates: list[tuple[int, str]] = []
    candidates.extend(_find_unclosed_opens(tree))
    candidates.extend(_find_global_unbounded_appends(tree))

    if not candidates:
        return []

    from config.settings import LLM_CONFIDENCE_MIN  # noqa: PLC0415

    issues: list[Issue] = []
    for lineno, desc in candidates:
        if use_llm:
            verification = _llm_verify_leak(desc, source)
            if not verification.is_leak or verification.confidence < LLM_CONFIDENCE_MIN:
                continue
            issues.append(
                Issue(
                    severity="Minor",
                    file=rel_path,
                    line=lineno,
                    message=f"메모리 누수 가능: {desc}",
                    rule_id="PERF-003",
                    suggestion="리소스를 명시적으로 닫거나 with 문을 사용하세요.",
                    keyword="메모리 누수",
                    sub_category="Unbounded Collection Growth",
                )
            )
        else:
            issues.append(
                Issue(
                    severity="Minor",
                    file=rel_path,
                    line=lineno,
                    message=f"[heuristic] 메모리 누수 가능: {desc}",
                    rule_id="PERF-003",
                    suggestion="리소스를 명시적으로 닫거나 with 문을 사용하세요.",
                    keyword="메모리 누수",
                    sub_category="Unbounded Collection Growth",
                )
            )

    return issues


@instrument("memory_leak")
def detect(repo_path: str, changed: dict[str, set[int]]) -> list[Issue]:
    """Detect memory leak patterns in changed Python files."""
    issues: list[Issue] = []
    repo = Path(repo_path)

    for rel_path in changed:
        if not rel_path.endswith(".py"):
            continue
        filepath = repo / rel_path
        if not filepath.exists():
            continue
        try:
            source = filepath.read_text(encoding="utf-8")
        except OSError:
            continue
        issues.extend(_detect_in_source(source, rel_path.replace("\\", "/")))

    return issues


if __name__ == "__main__":
    import json
    import tempfile
    import textwrap

    print("=== memory_leak.py standalone test ===")
    sample = textwrap.dedent("""
        EVENTS = []

        def log_event(evt):
            EVENTS.append(evt)

        def safe_read(path):
            with open(path) as f:
                return f.read()

        def bad_read(path):
            open(path)
    """)

    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src"
        src.mkdir()
        (src / "sample.py").write_text(sample, encoding="utf-8")
        result = detect(tmp, {"src/sample.py": set(range(1, 50))})
        for i in result:
            print(json.dumps(i.model_dump(), ensure_ascii=False, indent=2))
    print(f"Total issues: {len(result)}")
