"""Task 15b — memory_leak.py TDD tests.

AST candidate detection + LLM cross-check:
  AST: standalone open() call, endless append to a global list
  LLM: cross-checks candidates → drops confidence < 0.7
  Without a key: AST candidates as-is → [heuristic] prefix

Positive cases (must be caught): 4
Negative cases (must not be caught): 5  ← should be as many as the positives (PRD §5.4)
"""
import textwrap
from unittest.mock import patch

import pytest

from performance.memory_leak import detect, LeakVerification


# ────────────────────────────────────────────
# Helper
# ────────────────────────────────────────────

def _write_and_detect(tmp_path, code: str):
    src_dir = tmp_path / "src"
    src_dir.mkdir(parents=True, exist_ok=True)
    (src_dir / "f.py").write_text(textwrap.dedent(code), encoding="utf-8")
    changed = {"src/f.py": set(range(1, 100))}
    return detect(str(tmp_path), changed)


# ════════════════════════════════════════════
# Positive cases (4)
# ════════════════════════════════════════════

def test_standalone_open_heuristic_issue(tmp_path, monkeypatch):
    """Standalone open() call (no with/assignment) → PERF-003, [heuristic] prefix."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    issues = _write_and_detect(tmp_path, """
        open("data.txt")
    """)
    assert len(issues) == 1
    assert issues[0].rule_id == "PERF-003"
    assert issues[0].severity == "Minor"
    assert "[heuristic]" in issues[0].message


def test_global_list_append_heuristic_issue(tmp_path, monkeypatch):
    """Appending to a global list inside a function → PERF-003, [heuristic] prefix."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    issues = _write_and_detect(tmp_path, """
        CACHE = []

        def add_item(x):
            CACHE.append(x)
    """)
    assert len(issues) >= 1
    assert any(i.rule_id == "PERF-003" for i in issues)
    assert any("[heuristic]" in i.message for i in issues)


def test_llm_confirms_leak_issue(tmp_path, monkeypatch):
    """The LLM confirms the leak (confidence >= 0.7) → PERF-003, no [heuristic]."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    with patch("performance.memory_leak._llm_verify_leak") as mock_llm:
        mock_llm.return_value = LeakVerification(
            is_leak=True, confidence=0.9, reason="unclosed file handle"
        )
        issues = _write_and_detect(tmp_path, """
            open("data.txt")
        """)

    assert len(issues) >= 1
    assert issues[0].rule_id == "PERF-003"
    assert "[heuristic]" not in issues[0].message


def test_multiple_standalone_opens_multiple_issues(tmp_path, monkeypatch):
    """2 standalone open() calls → 2 issues (on different lines)."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    issues = _write_and_detect(tmp_path, """
        open("a.txt")
        open("b.txt")
    """)
    assert len(issues) == 2
    assert all(i.rule_id == "PERF-003" for i in issues)


# ════════════════════════════════════════════
# Negative cases — must not be caught (5)
# ════════════════════════════════════════════

def test_with_open_zero_issues(tmp_path, monkeypatch):
    """with open() → 0 issue (the file is closed automatically)."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    issues = _write_and_detect(tmp_path, """
        with open("data.txt") as f:
            content = f.read()
    """)
    assert len(issues) == 0


def test_assigned_open_zero_issues(tmp_path, monkeypatch):
    """fh = open(...) → 0 issue (assigned, so it can be closed)."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    issues = _write_and_detect(tmp_path, """
        fh = open("data.txt")
        content = fh.read()
        fh.close()
    """)
    assert len(issues) == 0


def test_local_list_append_zero_issues(tmp_path, monkeypatch):
    """Append to a local list (local variable inside a function) → 0 issue."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    issues = _write_and_detect(tmp_path, """
        def process(items):
            result = []
            for item in items:
                result.append(item)
            return result
    """)
    assert len(issues) == 0


def test_llm_low_confidence_zero_issues(tmp_path, monkeypatch):
    """LLM confidence < 0.7 → false positive removed → 0 issue."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    with patch("performance.memory_leak._llm_verify_leak") as mock_llm:
        mock_llm.return_value = LeakVerification(
            is_leak=True, confidence=0.5, reason="might be ok"
        )
        issues = _write_and_detect(tmp_path, """
            open("data.txt")
        """)

    assert len(issues) == 0


def test_llm_says_no_leak_zero_issues(tmp_path, monkeypatch):
    """LLM is_leak=False → 0 issue."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    with patch("performance.memory_leak._llm_verify_leak") as mock_llm:
        mock_llm.return_value = LeakVerification(
            is_leak=False, confidence=0.85, reason="short-lived object"
        )
        issues = _write_and_detect(tmp_path, """
            open("data.txt")
        """)

    assert len(issues) == 0
