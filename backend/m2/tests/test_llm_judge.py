"""llm_judge tests — mock no-op / Minor skip / re-judging / graceful fallback.

Must pass without a real LLM API (_call_llm_with_retry is mocked).
Forces USE_MOCK_LLM=false to check the real path logic, but stubs the LLM call.
"""

import asyncio

import pytest

from app.services import llm_judge
from shared.contracts import AnalysisContext, DeveloperProfile, IssueItem


def _issue(severity: str, rule_id: str = "SA-X") -> IssueItem:
    return IssueItem(
        severity=severity, line=1, file="a.py", message="m", rule_id=rule_id, suggestion="orig"
    )


def _ctx() -> AnalysisContext:
    return AnalysisContext(
        coding_conventions="snake_case 사용",
        previous_pr_issues=["N+1 쿼리"],
        architecture_docs=["서비스 레이어 분리"],
    )


# ── mock no-op ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_mock_is_noop(monkeypatch):
    monkeypatch.setenv("USE_MOCK_LLM", "true")
    issues = [_issue("Critical")]
    out = await llm_judge.judge_issues(issues, _ctx(), None)
    assert out is issues  # Original unchanged (harmless no-op)
    assert out[0].suggestion == "orig"


# ── Minor skip ────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_minor_skipped(monkeypatch):
    monkeypatch.setenv("USE_MOCK_LLM", "false")
    called = {"n": 0}

    async def _spy(prompt, model_id, max_retries=1):
        called["n"] += 1
        return {"severity": "Critical", "suggestion": "x"}

    monkeypatch.setattr(llm_judge, "_call_llm_with_retry", _spy)
    out = await llm_judge.judge_issues([_issue("Minor")], _ctx(), None)
    assert called["n"] == 0  # Minor does not call the LLM
    assert out[0].severity == "Minor"


# ── re-judging (updates severity/suggestion) ───────────────────────────────

@pytest.mark.asyncio
async def test_rejudge_updates_severity(monkeypatch):
    monkeypatch.setenv("USE_MOCK_LLM", "false")

    async def _fake(prompt, model_id, max_retries=1):
        return {"severity": "Critical", "suggestion": "parameterize query", "rationale": "r"}

    monkeypatch.setattr(llm_judge, "_call_llm_with_retry", _fake)
    out = await llm_judge.judge_issues([_issue("Major")], _ctx(), DeveloperProfile(id="d1"))
    assert out[0].severity == "Critical"
    assert out[0].suggestion == "parameterize query"


# ── parsing failure ({}) → keeps the original ──────────────────────────────

@pytest.mark.asyncio
async def test_empty_result_keeps_original(monkeypatch):
    monkeypatch.setenv("USE_MOCK_LLM", "false")

    async def _empty(prompt, model_id, max_retries=1):
        return {}

    monkeypatch.setattr(llm_judge, "_call_llm_with_retry", _empty)
    out = await llm_judge.judge_issues([_issue("Major")], _ctx(), None)
    assert out[0].severity == "Major"
    assert out[0].suggestion == "orig"


# ── per-issue exception → falls back to the original (never stops the run) ─

@pytest.mark.asyncio
async def test_exception_falls_back_to_original(monkeypatch):
    monkeypatch.setenv("USE_MOCK_LLM", "false")

    async def _boom(prompt, model_id, max_retries=1):
        raise RuntimeError("api down")

    monkeypatch.setattr(llm_judge, "_call_llm_with_retry", _boom)
    out = await llm_judge.judge_issues([_issue("Critical")], _ctx(), None)
    assert out[0].severity == "Critical"
    assert out[0].suggestion == "orig"


# ── timeout → keeps the original ───────────────────────────────────────────

@pytest.mark.asyncio
async def test_timeout_keeps_original(monkeypatch):
    monkeypatch.setenv("USE_MOCK_LLM", "false")
    monkeypatch.setattr(llm_judge, "LLM_TIMEOUT_SEC", 0.01)

    async def _slow(prompt, model_id, max_retries=1):
        await asyncio.sleep(1)
        return {"severity": "Minor", "suggestion": "x"}

    monkeypatch.setattr(llm_judge, "_call_llm_with_retry", _slow)
    out = await llm_judge.judge_issues([_issue("Major")], _ctx(), None)
    assert out[0].severity == "Major"


# ── summary recalculation ──────────────────────────────────────────────────

def test_summarize_recounts():
    s = llm_judge.summarize([_issue("Critical"), _issue("Major"), _issue("Minor")])
    assert (s.critical, s.major, s.minor) == (1, 1, 1)


# ── injects the 3 context fields into the prompt ───────────────────────────

def test_prompt_injects_context():
    p = llm_judge.build_judge_prompt(_issue("Major"), _ctx(), "junior", ["python"])
    assert "snake_case 사용" in p
    assert "N+1 쿼리" in p
    assert "서비스 레이어 분리" in p
