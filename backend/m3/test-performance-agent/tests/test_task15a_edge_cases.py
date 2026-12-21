"""Task 15a — edge_cases.py TDD tests.

Two modes:
  LLM mode  : with an API key → checked with a mocked _llm_detect_missing
  Heuristic : without an API key → based on argument names, messages get the [heuristic] prefix

Positive cases (must be caught): 4
Negative cases (must not be caught): 5  ← should be as many as the positives (PRD §5.4)
"""
import textwrap
from unittest.mock import patch

import pytest

from test_verification.edge_cases import detect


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
# Positive cases — heuristic mode (no API key, 4)
# ════════════════════════════════════════════

def test_price_arg_heuristic_issue(tmp_path, monkeypatch):
    """price argument → detects missing 0/negative edge cases, [heuristic] prefix."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    issues = _write_and_detect(tmp_path, """
        def calc(price):
            return price * 2
    """)
    assert len(issues) >= 1
    assert all(i.rule_id == "TEST-003" for i in issues)
    assert all(i.severity == "Minor" for i in issues)
    assert any("[heuristic]" in i.message for i in issues)


def test_rate_arg_heuristic_issue(tmp_path, monkeypatch):
    """rate argument → detects missing negative/>1 edge cases."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    issues = _write_and_detect(tmp_path, """
        def apply_discount(rate):
            return 1 - rate
    """)
    assert len(issues) >= 1
    assert all(i.rule_id == "TEST-003" for i in issues)


def test_ids_arg_heuristic_issue(tmp_path, monkeypatch):
    """ids argument → detects missing empty list/None edge cases."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    issues = _write_and_detect(tmp_path, """
        def fetch(ids):
            return [get_item(i) for i in ids]
    """)
    assert len(issues) >= 1
    assert all(i.rule_id == "TEST-003" for i in issues)


def test_llm_mode_issues_no_heuristic_prefix(tmp_path, monkeypatch):
    """With OPENAI_API_KEY, LLM mode → mocked _llm_detect_missing → no [heuristic]."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    with patch("test_verification.edge_cases._llm_detect_missing") as mock_llm:
        mock_llm.return_value = ["null input", "negative value"]
        issues = _write_and_detect(tmp_path, """
            def calc(price):
                return price * 2
        """)

    assert len(issues) >= 1
    assert any(i.rule_id == "TEST-003" for i in issues)
    assert not any("[heuristic]" in i.message for i in issues)


# ════════════════════════════════════════════
# Negative cases — must not be caught (5)
# ════════════════════════════════════════════

def test_no_args_function_zero_issues(tmp_path, monkeypatch):
    """Function without arguments → 0 issue (negative case stated in spec §7.3)."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    issues = _write_and_detect(tmp_path, """
        def get_all():
            return []
    """)
    assert len(issues) == 0


def test_unrecognized_args_zero_issues(tmp_path, monkeypatch):
    """Argument names without heuristic keywords (x, y) → 0 issue."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    issues = _write_and_detect(tmp_path, """
        def add_numbers(x, y):
            return x + y
    """)
    assert len(issues) == 0


def test_empty_file_zero_issues(tmp_path, monkeypatch):
    """Empty file → 0 issue."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    issues = _write_and_detect(tmp_path, "")
    assert len(issues) == 0


def test_file_not_in_repo_zero_issues(tmp_path, monkeypatch):
    """In changed but the file does not exist → 0 issue (graceful)."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    changed = {"src/nonexistent.py": set(range(1, 10))}
    issues = detect(str(tmp_path), changed)
    assert len(issues) == 0


def test_llm_returns_empty_zero_issues(tmp_path, monkeypatch):
    """The LLM returns an empty list → no issues."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    with patch("test_verification.edge_cases._llm_detect_missing") as mock_llm:
        mock_llm.return_value = []
        issues = _write_and_detect(tmp_path, """
            def calc(price):
                return price * 2
        """)

    assert len(issues) == 0
