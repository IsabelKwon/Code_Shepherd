"""B4: llm_refiner.py — LLM mode + heuristic fallback PR comment generation."""
from __future__ import annotations

import os
from unittest.mock import patch, MagicMock
import pytest

from contracts import CombinedIssue
import llm_refiner
from llm_refiner import refine


# ── helpers ──────────────────────────────────────────────────────────────────

def _make_issue(
    severity: str = "Major",
    rule_id: str = "N+1",
    file: str = "models.py",
    line: int = 42,
    message: str = "N+1 쿼리 감지됨",
    suggestion: str = "select_related 사용 권장",
    rag_context: str = "",
) -> CombinedIssue:
    return CombinedIssue(
        severity=severity,
        file=file,
        line=line,
        message=message,
        rule_id=rule_id,
        suggestion=suggestion,
        rag_context=rag_context,
    )


# ── empty issues ─────────────────────────────────────────────────────────────

class TestEmptyIssues:
    def test_empty_returns_pass_message(self):
        """Empty issue list → review passed ✅ message."""
        result = refine([], "lgtm", "mid")
        assert "리뷰 통과" in result or "✅" in result

    def test_empty_issues_no_api_call(self):
        """No LLM call when there are no issues."""
        with patch.object(llm_refiner, "_call_llm") as mock_llm:
            refine([], "lgtm", "mid")
            mock_llm.assert_not_called()


# ── heuristic mode (no API key) ──────────────────────────────────────────────

class TestHeuristicMode:
    """Builds the markdown template directly when _has_api_key() → False."""

    def test_header_contains_verdict(self):
        """The header includes the verdict."""
        with patch.object(llm_refiner, "_has_api_key", return_value=False):
            result = refine([_make_issue()], "rework", "mid")
        assert "rework" in result

    def test_header_has_autorev_emoji(self):
        """Includes the '## 🤖 자동 리뷰' (automated review) header."""
        with patch.object(llm_refiner, "_has_api_key", return_value=False):
            result = refine([_make_issue()], "rework", "mid")
        assert "## 🤖 자동 리뷰" in result

    def test_header_contains_major_count(self):
        """The header includes the 'Major 1' count."""
        issue = _make_issue(severity="Major")
        with patch.object(llm_refiner, "_has_api_key", return_value=False):
            result = refine([issue], "rework", "mid")
        assert "Major 1" in result

    def test_header_contains_minor_count(self):
        """The header includes the 'Minor N' count."""
        issues = [_make_issue(severity="Minor"), _make_issue(severity="Minor", rule_id="R2", line=10)]
        with patch.object(llm_refiner, "_has_api_key", return_value=False):
            result = refine(issues, "lgtm", "mid")
        assert "Minor 2" in result

    def test_subheader_contains_severity_and_rule_id(self):
        """Includes the ### {emoji} {severity}: {rule_id} structure."""
        issue = _make_issue(severity="Major", rule_id="N+1")
        with patch.object(llm_refiner, "_has_api_key", return_value=False):
            result = refine([issue], "rework", "mid")
        assert "Major" in result
        assert "N+1" in result
        assert "###" in result

    def test_subheader_contains_file_and_line(self):
        """The subheader includes file name:line."""
        issue = _make_issue(file="models.py", line=42)
        with patch.object(llm_refiner, "_has_api_key", return_value=False):
            result = refine([issue], "rework", "mid")
        assert "models.py" in result
        assert "42" in result

    def test_suggestion_in_body(self):
        """The suggestion is included in the body (💡 prefix)."""
        issue = _make_issue(suggestion="select_related 사용 권장")
        with patch.object(llm_refiner, "_has_api_key", return_value=False):
            result = refine([issue], "rework", "mid")
        assert "select_related 사용 권장" in result
        assert "💡" in result

    def test_message_in_body(self):
        """The issue message is included in the body."""
        issue = _make_issue(message="N+1 쿼리 감지됨")
        with patch.object(llm_refiner, "_has_api_key", return_value=False):
            result = refine([issue], "rework", "mid")
        assert "N+1 쿼리 감지됨" in result

    def test_no_api_key_never_calls_llm(self):
        """No key → _call_llm is never called."""
        with patch.object(llm_refiner, "_has_api_key", return_value=False):
            with patch.object(llm_refiner, "_call_llm") as mock_llm:
                refine([_make_issue()], "rework", "mid")
                mock_llm.assert_not_called()

    def test_multiple_issues_all_included(self):
        """Several issues → all included in the markdown."""
        issues = [
            _make_issue(rule_id="R1", file="a.py", line=1),
            _make_issue(rule_id="R2", file="b.py", line=2, severity="Minor"),
        ]
        with patch.object(llm_refiner, "_has_api_key", return_value=False):
            result = refine(issues, "rework", "mid")
        assert "R1" in result
        assert "R2" in result
        assert "a.py" in result
        assert "b.py" in result


# ── LLM mode (with an API key) ───────────────────────────────────────────────

class TestLLMMode:
    """Calls _call_llm when _has_api_key() → True."""

    def test_llm_called_when_key_present(self):
        """With a key → _call_llm is called once."""
        with patch.object(llm_refiner, "_has_api_key", return_value=True):
            with patch.object(llm_refiner, "_call_llm", return_value="## LLM result") as mock_llm:
                result = refine([_make_issue()], "rework", "mid")
                mock_llm.assert_called_once()
                assert result == "## LLM result"

    def test_junior_tone_in_prompt(self):
        """junior level → the prompt includes the junior tone hint."""
        with patch.object(llm_refiner, "_has_api_key", return_value=True):
            with patch.object(llm_refiner, "_call_llm", return_value="## ok") as mock_llm:
                refine([_make_issue()], "rework", "junior")
                prompt_arg = mock_llm.call_args[0][0]
                # Includes either the keyword "junior" or the Korean hint
                assert (
                    "junior" in prompt_arg.lower()
                    or "자세" in prompt_arg
                    or "예시" in prompt_arg
                )

    def test_senior_tone_in_prompt(self):
        """senior level → the prompt includes the senior tone hint."""
        with patch.object(llm_refiner, "_has_api_key", return_value=True):
            with patch.object(llm_refiner, "_call_llm", return_value="## ok") as mock_llm:
                refine([_make_issue()], "rework", "senior")
                prompt_arg = mock_llm.call_args[0][0]
                assert (
                    "senior" in prompt_arg.lower()
                    or "한 줄" in prompt_arg
                    or "요약" in prompt_arg
                )

    def test_mid_tone_in_prompt(self):
        """mid level → the prompt includes the mid tone hint."""
        with patch.object(llm_refiner, "_has_api_key", return_value=True):
            with patch.object(llm_refiner, "_call_llm", return_value="## ok") as mock_llm:
                refine([_make_issue()], "rework", "mid")
                prompt_arg = mock_llm.call_args[0][0]
                assert (
                    "mid" in prompt_arg.lower()
                    or "핵심" in prompt_arg
                    or "개선" in prompt_arg
                )

    def test_llm_result_returned_as_is(self):
        """The LLM's return value is returned unchanged."""
        expected = "## 🤖 자동 리뷰 (rework · Major 1 · Minor 0)\n\nsome content"
        with patch.object(llm_refiner, "_has_api_key", return_value=True):
            with patch.object(llm_refiner, "_call_llm", return_value=expected):
                result = refine([_make_issue()], "rework", "mid")
                assert result == expected


# ── RAG: in-house guide citation (R8 · design doc §5ⓑ) ────────────────────────

class TestRagContextInPrompt:
    """Checks with an LLM mock that rag_context (in-house guide) goes into the prompt."""

    def test_rag_context_text_in_prompt(self):
        """If an issue has a rag_context, its content is included in the prompt."""
        issue = _make_issue(rag_context="📖 사내 가이드: selectinload 표준입니다")
        with patch.object(llm_refiner, "_has_api_key", return_value=True):
            with patch.object(llm_refiner, "_call_llm", return_value="## ok") as mock_llm:
                refine([issue], "rework", "junior")
                prompt = mock_llm.call_args[0][0]
        assert "selectinload 표준입니다" in prompt

    def test_rag_context_triggers_citation_instruction(self):
        """With a rag_context, a 'cite' instruction is added to the prompt (so that Gemini really cites it)."""
        issue = _make_issue(rag_context="사내 ORM 가이드 내용")
        with patch.object(llm_refiner, "_has_api_key", return_value=True):
            with patch.object(llm_refiner, "_call_llm", return_value="## ok") as mock_llm:
                refine([issue], "rework", "mid")
                prompt = mock_llm.call_args[0][0]
        assert "인용" in prompt

    def test_no_rag_context_no_guide_section(self):
        """Without a rag_context, the in-house guide section/instruction is left out (clean prompt)."""
        issue = _make_issue(rag_context="")
        with patch.object(llm_refiner, "_has_api_key", return_value=True):
            with patch.object(llm_refiner, "_call_llm", return_value="## ok") as mock_llm:
                refine([issue], "rework", "mid")
                prompt = mock_llm.call_args[0][0]
        assert "사내 가이드" not in prompt

    def test_only_issue_with_context_gets_guide(self):
        """Even if only some issues have a rag_context, its content is included in the prompt."""
        issues = [
            _make_issue(rule_id="R1", line=1, rag_context=""),
            _make_issue(rule_id="R2", line=2, rag_context="📖 결제 모듈 테스트 가이드"),
        ]
        with patch.object(llm_refiner, "_has_api_key", return_value=True):
            with patch.object(llm_refiner, "_call_llm", return_value="## ok") as mock_llm:
                refine(issues, "rework", "mid")
                prompt = mock_llm.call_args[0][0]
        assert "결제 모듈 테스트 가이드" in prompt


# ── _has_api_key unit tests ──────────────────────────────────────────────────

class TestHasApiKey:
    def test_no_keys_returns_false(self):
        env = {"OPENAI_API_KEY": "", "ANTHROPIC_API_KEY": "", "GOOGLE_API_KEY": ""}
        with patch.dict(os.environ, env):
            from llm_refiner import _has_api_key
            assert _has_api_key() is False

    def test_only_google_key_counts(self):
        # Standardized on Gemini: False without GOOGLE, even with an OpenAI/Anthropic key
        env = {"OPENAI_API_KEY": "sk-test", "ANTHROPIC_API_KEY": "ant-test", "GOOGLE_API_KEY": ""}
        with patch.dict(os.environ, env):
            from llm_refiner import _has_api_key
            assert _has_api_key() is False

    def test_google_key_returns_true(self):
        env = {"GOOGLE_API_KEY": "goog-test"}
        with patch.dict(os.environ, env):
            from llm_refiner import _has_api_key
            assert _has_api_key() is True
