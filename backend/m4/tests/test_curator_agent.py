"""T11 unit tests — Curator agent (developer profile + issue → curator_instruction, D22) (mock-based, no real LLM).

User journey:
  As the Phase 2 learning pipeline, I want to ask the Curator agent for a
  curator_instruction built from a developer's profile and the current review
  issue, so that depth/card_type/RAG search fields can be chosen dynamically for this developer
  (D22 — replaces the fixed rules D16/D18/D15 of Phase 1).
"""

import asyncio
import json
import uuid
from types import SimpleNamespace

import pytest

from app.kms.search_adapter import build_search1_text, build_search2_text
from app.models.review_issue import ReviewIssue
from app.pipeline import curator_agent as curator_agent_module
from app.pipeline.curator_agent import DeveloperProfile, curator_agent


def make_issue(**overrides) -> ReviewIssue:
    defaults = dict(
        id=uuid.uuid4(),
        severity="critical",
        keyword="SQL Injection",
        sub_category="input validation",
        code_context="상품 검색 기능 — 사용자 입력을 쿼리에 직접 삽입",
        code_snippet=(
            "def search_products(keyword):\n"
            "    query = f\"SELECT * FROM products WHERE name LIKE '%{keyword}%'\"\n"
            "    return db.execute(query)"
        ),
        suggestion="파라미터 바인딩을 사용해 쿼리를 작성한다",
        programming_language="Python",
        framework="FastAPI",
        framework_version="0.104.0",
        name_of_function="search_products",
    )
    defaults.update(overrides)
    return ReviewIssue(**defaults)


def make_profile(**overrides) -> DeveloperProfile:
    defaults: DeveloperProfile = {
        "weak_categories": ["input validation", "authentication"],
        "past_mistakes": ["SQL Injection (review_issue#1)", "SQL Injection (review_issue#2)"],
    }
    defaults.update(overrides)
    return defaults


FIXED_INSTRUCTION = {
    "depth": "deep",
    "focus": "파라미터 바인딩 vs 문자열 포매팅의 차이",
    "analogy": "자물쇠에 맞는 열쇠를 매번 새로 깎지 않고 마스터키 틀에 끼워 쓰는 것",
    "key_points": ["사용자 입력은 절대 쿼리 문자열에 직접 삽입하지 않는다", "파라미터 바인딩을 사용한다"],
    "card_type": "code_fix",
    "query_fields": {
        "보안": "SQL Injection 방지 가이드",
        "코딩컨벤션": "파라미터 바인딩 코딩 컨벤션",
        "코드성능검증": "SQL Injection 학습 자료",
    },
}

EMPTY_QUERY_FIELDS_INSTRUCTION = {
    "depth": "deep",
    "focus": "파라미터 바인딩 vs 문자열 포매팅의 차이",
    "analogy": "자물쇠에 맞는 열쇠를 매번 새로 깎지 않고 마스터키 틀에 끼워 쓰는 것",
    "key_points": ["사용자 입력은 절대 쿼리 문자열에 직접 삽입하지 않는다", "파라미터 바인딩을 사용한다"],
    "card_type": "code_fix",
    "query_fields": {
        "보안": "",
        "코딩컨벤션": "",
        "코드성능검증": "",
    },
}


def _capture_curator_prompt(monkeypatch) -> list[str]:
    """Replaces genai.GenerativeModel to capture the prompt string that curator_agent actually builds."""
    captured: list[str] = []

    class FakeGenerativeModel:
        def __init__(self, *_args, **_kwargs):
            pass

        async def generate_content_async(self, prompt, **_kwargs):
            captured.append(prompt)
            return SimpleNamespace(text=json.dumps(FIXED_INSTRUCTION))

    monkeypatch.setattr(curator_agent_module.genai, "GenerativeModel", FakeGenerativeModel)
    return captured


@pytest.mark.asyncio
async def test_curator_agent_returns_curator_instruction_with_expected_keys(monkeypatch):
    """Returns the JSON from the LLM as-is, as a dict with the 6 keys of the D22 contract (depth/focus/analogy/key_points/card_type/query_fields)."""
    _capture_curator_prompt(monkeypatch)

    instruction = await curator_agent(profile=make_profile(), issue=make_issue())

    assert instruction == FIXED_INSTRUCTION
    assert set(instruction.keys()) == {"depth", "focus", "analogy", "key_points", "card_type", "query_fields"}


@pytest.mark.asyncio
async def test_curator_agent_prompt_includes_profile_and_issue_details(monkeypatch):
    """The prompt includes the developer's weak areas (weak_categories)/past mistakes (past_mistakes) and this issue's keyword/severity."""
    captured = _capture_curator_prompt(monkeypatch)
    profile = make_profile(weak_categories=["input validation"], past_mistakes=["SQL Injection 반복 발생"])
    issue = make_issue(keyword="SQL Injection", severity="critical")

    await curator_agent(profile=profile, issue=issue)

    prompt = captured[0]
    assert "input validation" in prompt
    assert "SQL Injection 반복 발생" in prompt
    assert "SQL Injection" in prompt
    assert "critical" in prompt


@pytest.mark.asyncio
async def test_curator_agent_prompt_includes_code_and_language_details(monkeypatch):
    """The prompt includes sub_category/code_context/code_snippet/programming_language/framework/
    framework_version, which D15 used to build the RAG search text (query_fields) — each search category
    used different issue fields, so the Curator can refer to the same fields when it builds query_fields (T13)."""
    captured = _capture_curator_prompt(monkeypatch)

    await curator_agent(profile=make_profile(), issue=make_issue())

    prompt = captured[0]
    assert "input validation" in prompt  # sub_category
    assert "상품 검색 기능" in prompt  # code_context
    assert "search_products" in prompt  # code_snippet
    assert "Python" in prompt  # programming_language
    assert "FastAPI" in prompt  # framework
    assert "0.104.0" in prompt  # framework_version


@pytest.mark.asyncio
async def test_curator_agent_prompt_omits_retry_hint_when_first_attempt(monkeypatch):
    """The first call (hint=None) has no retry guidance in the prompt — so unnecessary instructions do not sway the result."""
    captured = _capture_curator_prompt(monkeypatch)

    await curator_agent(profile=make_profile(), issue=make_issue())

    prompt = captured[0]
    assert "검색 범위를 좁혀" not in prompt
    assert "다른 설명 방식" not in prompt


@pytest.mark.asyncio
async def test_curator_agent_prompt_narrows_query_on_low_faithfulness_hint(monkeypatch):
    """With hint='narrow_query' (D26 — low_faithfulness retry), an instruction to narrow the query_fields search scope is added."""
    captured = _capture_curator_prompt(monkeypatch)

    await curator_agent(profile=make_profile(), issue=make_issue(), hint="narrow_query")

    prompt = captured[0]
    assert "검색 범위를 좁혀" in prompt
    assert "다른 설명 방식" not in prompt


@pytest.mark.asyncio
async def test_curator_agent_prompt_changes_framing_on_low_relevancy_hint(monkeypatch):
    """With hint='change_framing' (D26 — low_relevancy retry), an instruction to change how the card explains things is added."""
    captured = _capture_curator_prompt(monkeypatch)

    await curator_agent(profile=make_profile(), issue=make_issue(), hint="change_framing")

    prompt = captured[0]
    assert "다른 설명 방식" in prompt
    assert "검색 범위를 좁혀" not in prompt


@pytest.mark.asyncio
async def test_curator_agent_uses_curator_model(monkeypatch):
    """Creates the GenerativeModel with gemini-2.5-flash (D22/D27 — low-cost model)."""
    captured_model_names: list[str] = []

    class FakeGenerativeModel:
        def __init__(self, model_name, *_args, **_kwargs):
            captured_model_names.append(model_name)

        async def generate_content_async(self, _prompt, **_kwargs):
            return SimpleNamespace(text=json.dumps(FIXED_INSTRUCTION))

    monkeypatch.setattr(curator_agent_module.genai, "GenerativeModel", FakeGenerativeModel)

    await curator_agent(profile=make_profile(), issue=make_issue())

    assert captured_model_names == ["gemini-2.5-flash"]


@pytest.mark.asyncio
async def test_curator_agent_fills_empty_security_and_convention_query_fields_with_d15_fallback(monkeypatch):
    """If curator_agent returns empty strings for the "보안"/"코딩컨벤션" query_fields, embed_query("") makes
    rag_search return None, giving llm_fallback=True (a false positive) — filling them with the fixed D15 search text
    (build_search1_text/build_search2_text) prevents this. "코드성능검증" has no effect on the llm_fallback
    decision, so it is left empty."""

    class FakeGenerativeModel:
        def __init__(self, *_args, **_kwargs):
            pass

        async def generate_content_async(self, _prompt, **_kwargs):
            return SimpleNamespace(text=json.dumps(EMPTY_QUERY_FIELDS_INSTRUCTION))

    monkeypatch.setattr(curator_agent_module.genai, "GenerativeModel", FakeGenerativeModel)
    issue = make_issue()

    instruction = await curator_agent(profile=make_profile(), issue=issue)

    assert instruction["query_fields"]["보안"] == build_search1_text(issue)
    assert instruction["query_fields"]["코딩컨벤션"] == build_search2_text(issue)
    assert instruction["query_fields"]["코드성능검증"] == ""


@pytest.mark.asyncio
async def test_curator_agent_raises_timeout_error_when_gemini_hangs(monkeypatch):
    """If the Gemini call hangs without a response, raises TimeoutError after GEMINI_TIMEOUT_SECONDS — otherwise
    the background task (_run_card_generation) hangs without an exception and the plan stays in
    status='running' forever with error_message=None (a bug that actually happened during regeneration)."""
    monkeypatch.setattr(curator_agent_module, "GEMINI_TIMEOUT_SECONDS", 0.05)

    class HangingGenerativeModel:
        def __init__(self, *_args, **_kwargs):
            pass

        async def generate_content_async(self, _prompt, **_kwargs):
            await asyncio.sleep(10)

    monkeypatch.setattr(curator_agent_module.genai, "GenerativeModel", HangingGenerativeModel)

    with pytest.raises(TimeoutError):
        await curator_agent(profile=make_profile(), issue=make_issue())
