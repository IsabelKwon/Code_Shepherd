"""T2 pipeline unit tests — RAG search + card generation (mock-based, no real DB/LLM)."""

import asyncio
import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from langsmith import traceable
from langsmith.run_helpers import get_current_run_tree, tracing_context

from app.kms.search_adapter import SearchAdapter, build_search1_text, build_search2_text, rag_search
from app.models.review_issue import ReviewIssue
from app.pipeline import learn_pipeline
from app.pipeline.curator_agent import DeveloperProfile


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


def make_doc(content: str) -> dict:
    return {"content": content, "metadata": {"category": "x"}, "similarity": 0.9}


class FakeAdapter(SearchAdapter):
    """Test double that returns preset results in order for each search() call."""

    def __init__(self, results_by_call: list[list[dict]]):
        self._results = list(results_by_call)
        self.calls: list[dict] = []

    async def search(self, embedding, category=None, limit=5):
        self.calls.append({"embedding": embedding, "category": category, "limit": limit})
        return self._results.pop(0)


FIXED_CARD = {
    "explanation": "SQL Injection은 사용자 입력을 검증 없이 쿼리에 삽입할 때 발생합니다.",
    "core_summary": "항상 파라미터 바인딩을 사용하세요.",
    "after_code": (
        "def search_products(keyword):\n"
        "    return db.execute(text('SELECT * FROM products WHERE name LIKE :kw'), {'kw': f'%{keyword}%'})"
    ),
    "recommendations": ["OWASP SQL Injection Prevention Cheat Sheet"],
}

FALLBACK_CARD = {
    "explanation": "RAG 컨텍스트 없이 LLM 자체 지식만으로 생성된 SQL Injection 설명입니다.",
    "core_summary": "사용자 입력은 항상 파라미터 바인딩으로 처리하세요.",
    "after_code": None,
    "recommendations": ["OWASP Top 10 — Injection"],
}

PASSED_RESULT = {"passed": True, "reason": None}
FAILED_RESULT = {"passed": False, "reason": None}
FAILED_RESULT_LOW_FAITHFULNESS = {"passed": False, "reason": "low_faithfulness"}
FAILED_RESULT_LOW_RELEVANCY = {"passed": False, "reason": "low_relevancy"}

FIXED_CURATOR_INSTRUCTION = {
    "depth": "deep",
    "focus": "파라미터 바인딩 vs 문자열 포매팅의 차이",
    "analogy": "자물쇠에 맞는 열쇠를 매번 새로 깎지 않고 마스터키 틀에 끼워 쓰는 것",
    "key_points": ["사용자 입력은 절대 쿼리 문자열에 직접 삽입하지 않는다"],
    "card_type": "code_fix",
    "query_fields": {
        "보안": "SQL Injection 방지 가이드",
        "코딩컨벤션": "파라미터 바인딩 코딩 컨벤션",
        "코드성능검증": "SQL Injection 학습 자료",
    },
}

RETRY_CURATOR_INSTRUCTION = {
    **FIXED_CURATOR_INSTRUCTION,
    "query_fields": {
        "보안": "SQL Injection 방지 가이드 (재검색)",
        "코딩컨벤션": "파라미터 바인딩 코딩 컨벤션 (재검색)",
        "코드성능검증": "SQL Injection 학습 자료 (재검색)",
    },
}

# mock_build_card patches learn_pipeline.build_card in every test (autouse),
# so keep the original function from before the patch to test build_card's own prompt-building logic.
_REAL_BUILD_CARD = learn_pipeline.build_card

# mock_ragas_eval patches learn_pipeline.ragas_eval in every test (autouse),
# so keep the original function from before the patch to test ragas_eval's own implementation (parallel scoring etc.).
_REAL_RAGAS_EVAL = learn_pipeline.ragas_eval


@pytest.fixture(autouse=True)
def mock_embed_query():
    with patch.object(learn_pipeline, "embed_query", new=AsyncMock(return_value=[0.1] * 1024)) as mocked:
        yield mocked


@pytest.fixture(autouse=True)
def mock_build_card():
    with patch.object(learn_pipeline, "build_card", new=AsyncMock(return_value=dict(FIXED_CARD))) as mocked:
        yield mocked


@pytest.fixture(autouse=True)
def mock_ragas_eval():
    """Passes on the first attempt by default — only tests of failure scenarios override it with side_effect."""
    with patch.object(learn_pipeline, "ragas_eval", new=AsyncMock(return_value=dict(PASSED_RESULT))) as mocked:
        yield mocked


@pytest.fixture(autouse=True)
def mock_fallback_card():
    with patch.object(learn_pipeline, "fallback_card", new=AsyncMock(return_value=dict(FALLBACK_CARD))) as mocked:
        yield mocked


@pytest.fixture(autouse=True)
def mock_curator_agent():
    """Returns the same FIXED_CURATOR_INSTRUCTION on every call by default — only tests of the D26 retry flow
    use side_effect to give the first and retry calls different query_fields."""
    with patch.object(learn_pipeline, "curator_agent", new=AsyncMock(return_value=dict(FIXED_CURATOR_INSTRUCTION))) as mocked:
        yield mocked


@pytest.mark.asyncio
async def test_build_card_success_returns_completed_plan(mock_build_card):
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
    ])

    plan = await learn_pipeline.generate_card(issue, adapter)

    assert plan.issue_id == issue.id
    assert plan.status == "completed"
    assert plan.llm_fallback is False
    assert plan.error_message is None
    assert plan.card_content["before_code"] == issue.code_snippet
    assert plan.card_content["explanation"] == FIXED_CARD["explanation"]
    mock_build_card.assert_awaited_once()


@pytest.mark.asyncio
async def test_generate_card_uses_curator_query_fields_for_rag_search(mock_embed_query, mock_curator_agent):
    """generate_card uses the query_fields chosen by curator_agent (보안/코딩컨벤션/코드성능검증) as RAG search text
    instead of the fixed D15 search text (build_search1/2/3_text) (T13/D22 — replaces the D15 rule)."""
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
    ])

    await learn_pipeline.generate_card(issue, adapter)

    query_fields = FIXED_CURATOR_INSTRUCTION["query_fields"]
    called_texts = [call.args[0] for call in mock_embed_query.await_args_list]
    assert called_texts == [query_fields["보안"], query_fields["코딩컨벤션"], query_fields["코드성능검증"]]


@pytest.mark.asyncio
async def test_generate_card_routes_concept_docs_to_performance_category_when_security_is_fallback(mock_curator_agent):
    """If query_fields["보안"] equals the D15 fallback (build_search1_text) — meaning Gemini judged "this issue
    is unrelated to security" and left it empty — the "concept explanation" references (docs_concept) are searched in the
    "코드성능검증" category instead of "보안", with the embedding of query_fields["코드성능검증"] (D37)."""
    issue = make_issue()
    security_embedding = [0.1] * 1024
    performance_embedding = [0.3] * 1024
    embeddings_by_text = {
        build_search1_text(issue): security_embedding,
        "파라미터 바인딩 코딩 컨벤션": [0.2] * 1024,
        "시간복잡도 최적화 가이드": performance_embedding,
    }
    instruction = {
        **FIXED_CURATOR_INSTRUCTION,
        "query_fields": {
            "보안": build_search1_text(issue),  # D15 fallback applied = a sign that Gemini left it empty
            "코딩컨벤션": "파라미터 바인딩 코딩 컨벤션",
            "코드성능검증": "시간복잡도 최적화 가이드",
        },
    }
    mock_curator_agent.return_value = instruction

    async def fake_embed_query(text):
        return embeddings_by_text[text]

    adapter = FakeAdapter([
        [make_doc("performance concept doc 1"), make_doc("performance concept doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("performance recommend doc 1"), make_doc("performance recommend doc 2")],
    ])

    with patch.object(learn_pipeline, "embed_query", side_effect=fake_embed_query):
        await learn_pipeline.generate_card(issue, adapter)

    assert adapter.calls[0]["category"] == "코드성능검증"
    assert adapter.calls[0]["embedding"] == performance_embedding


@pytest.mark.asyncio
async def test_generate_card_routes_recommend_docs_to_security_category_when_performance_is_empty(mock_curator_agent):
    """If query_fields["코드성능검증"] is an empty string — Gemini judged "this issue is unrelated to
    performance", and "코드성능검증" is not covered by the D15 fallback so it stays empty — the "recommended
    learning" references (docs_recommend) are searched in the "보안" category instead of "코드성능검증", with the
    embedding of query_fields["보안"] (D37)."""
    issue = make_issue()
    security_embedding = [0.1] * 1024
    embeddings_by_text = {
        "SQL Injection 방지 가이드": security_embedding,
        "파라미터 바인딩 코딩 컨벤션": [0.2] * 1024,
        "": [0.0] * 1024,
    }
    instruction = {
        **FIXED_CURATOR_INSTRUCTION,
        "query_fields": {
            "보안": "SQL Injection 방지 가이드",
            "코딩컨벤션": "파라미터 바인딩 코딩 컨벤션",
            "코드성능검증": "",  # Left empty by Gemini (no fallback)
        },
    }
    mock_curator_agent.return_value = instruction

    async def fake_embed_query(text):
        return embeddings_by_text[text]

    adapter = FakeAdapter([
        [make_doc("security concept doc 1"), make_doc("security concept doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("security recommend doc 1"), make_doc("security recommend doc 2")],
    ])

    with patch.object(learn_pipeline, "embed_query", side_effect=fake_embed_query):
        await learn_pipeline.generate_card(issue, adapter)

    assert adapter.calls[2]["category"] == "보안"
    assert adapter.calls[2]["embedding"] == security_embedding


@pytest.mark.asyncio
async def test_generate_card_embeds_query_fields_concurrently(mock_curator_agent):
    """The 3 embed_query calls for query_fields (보안/코딩컨벤션/코드성능검증) run concurrently with
    asyncio.gather, so the latency must be the maximum rather than the sum."""
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("d1"), make_doc("d2")],
        [make_doc("d3"), make_doc("d4")],
        [make_doc("d5"), make_doc("d6")],
    ])

    in_flight = 0
    max_in_flight = 0

    async def fake_embed_query(_text):
        nonlocal in_flight, max_in_flight
        in_flight += 1
        max_in_flight = max(max_in_flight, in_flight)
        await asyncio.sleep(0)
        in_flight -= 1
        return [0.1] * 1024

    with patch.object(learn_pipeline, "embed_query", side_effect=fake_embed_query):
        await learn_pipeline.generate_card(issue, adapter)

    assert max_in_flight == 3


@pytest.mark.asyncio
async def test_generate_card_passes_curator_instruction_to_build_card(mock_build_card, mock_curator_agent):
    """generate_card passes the curator_instruction (D22) made by curator_agent to build_card unchanged (T14/D23, additive)."""
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
    ])

    await learn_pipeline.generate_card(issue, adapter)

    assert mock_build_card.call_args.kwargs["curator_instruction"] == FIXED_CURATOR_INSTRUCTION


@pytest.mark.asyncio
async def test_generate_card_calls_curator_agent_with_profile_and_issue(mock_curator_agent):
    """generate_card passes the profile given by the caller (D22 DeveloperProfile) to curator_agent unchanged."""
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("d1"), make_doc("d2")],
        [make_doc("d3"), make_doc("d4")],
        [make_doc("d5"), make_doc("d6")],
    ])
    profile: DeveloperProfile = {"weak_categories": ["input validation"], "past_mistakes": ["SQL Injection"]}

    await learn_pipeline.generate_card(issue, adapter, profile=profile)

    assert mock_curator_agent.call_args.kwargs["profile"] == profile
    assert mock_curator_agent.call_args.kwargs["issue"] is issue


@pytest.mark.asyncio
async def test_generate_card_defaults_to_empty_profile_when_not_given(mock_curator_agent):
    """Without a profile, curator_agent is called with an empty one (weak_categories/past_mistakes=[])."""
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("d1"), make_doc("d2")],
        [make_doc("d3"), make_doc("d4")],
        [make_doc("d5"), make_doc("d6")],
    ])

    await learn_pipeline.generate_card(issue, adapter)

    assert mock_curator_agent.call_args.kwargs["profile"] == {"weak_categories": [], "past_mistakes": []}


@pytest.mark.asyncio
async def test_rag_retries_without_domain_when_results_empty():
    adapter = FakeAdapter([
        [],  # 1st: with the category filter → 0 results (fewer than 2)
        [make_doc("fallback doc 1"), make_doc("fallback doc 2")],  # Retry: category=None → 2 results
    ])

    docs = await rag_search(adapter, embedding=[0.1] * 1024, category="security_guide")

    assert len(adapter.calls) == 2
    assert adapter.calls[0]["category"] == "security_guide"
    assert adapter.calls[1]["category"] is None  # D15: retry after removing the domain (category)
    assert docs is not None
    assert len(docs) == 2


@pytest.mark.asyncio
async def test_pgvector_empty_result_triggers_fallback():
    adapter = FakeAdapter([
        [],  # 1st: category filter → 0 results
        [],  # Retry: category=None → still 0 results
    ])

    docs = await rag_search(adapter, embedding=[0.1] * 1024, category="coding_convention")

    assert docs is None  # → signal for the LLM-generated fallback
    assert len(adapter.calls) == 2


@pytest.mark.asyncio
async def test_embed_query_api_timeout_stores_error_message(mock_embed_query):
    mock_embed_query.side_effect = httpx.TimeoutException("Ollama embedding request timed out")
    issue = make_issue()
    adapter = FakeAdapter([])

    plan = await learn_pipeline.generate_card(issue, adapter)

    assert plan.status == "failed"
    assert plan.error_message is not None
    assert "timeout" in plan.error_message.lower()
    assert plan.card_content is None
    assert adapter.calls == []  # Fails at the embedding stage → never reaches the RAG search


@pytest.mark.asyncio
async def test_build_card_without_code_snippet_uses_metadata_rag():
    issue = make_issue(code_snippet=None, name_of_function="process_payment")
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
    ])

    plan = await learn_pipeline.generate_card(issue, adapter)

    search2_text = build_search2_text(issue)
    assert "code_snippet" not in search2_text  # No code_snippet → falls back to a metadata-based query
    assert "keyword: SQL Injection" in search2_text
    assert "language: Python" in search2_text

    assert plan.card_content["before_code"] is None


def test_depth_is_deep_when_severity_critical():
    """With severity=critical, depth is set to 'deep' (D18)."""
    issue = make_issue(severity="critical")
    assert learn_pipeline.determine_depth(issue) == "deep"


def test_depth_is_deep_when_severity_high():
    """With severity=high, depth is set to 'deep' (D18, T10 acceptance criterion)."""
    issue = make_issue(severity="high")
    assert learn_pipeline.determine_depth(issue) == "deep"


def test_depth_is_quick_when_severity_low_and_mistake_count_below_threshold():
    """With a low severity and mistake_count below 3, depth is set to 'quick' (D18, T10 acceptance criterion)."""
    issue = make_issue(severity="low")
    assert learn_pipeline.determine_depth(issue, mistake_count=2) == "quick"


@pytest.mark.asyncio
async def test_generate_card_forwards_mistake_count_to_depth_decision(mock_build_card):
    """generate_card passes the mistake_count it receives to determine_depth unchanged to choose depth (D18) —
    guards against callers omitting mistake_count, which would always count as 0 and disable the repeated-mistake rule."""
    issue = make_issue(severity="low")
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
    ])

    await learn_pipeline.generate_card(issue, adapter, mistake_count=3)

    assert mock_build_card.call_args.kwargs["depth"] == "deep"


def test_depth_is_deep_when_mistake_count_reaches_threshold():
    """Even with a low severity, depth is set to 'deep' when mistake_count is 3 or more (D18)."""
    issue = make_issue(severity="low")
    assert learn_pipeline.determine_depth(issue, mistake_count=3) == "deep"


def _capture_builder_prompt(monkeypatch) -> list[str]:
    """Replaces genai.GenerativeModel to capture the prompt string that build_card actually builds."""
    captured: list[str] = []

    class FakeGenerativeModel:
        def __init__(self, *_args, **_kwargs):
            pass

        async def generate_content_async(self, prompt, **_kwargs):
            captured.append(prompt)
            return SimpleNamespace(text=json.dumps(FIXED_CARD))

    monkeypatch.setattr(learn_pipeline.genai, "GenerativeModel", FakeGenerativeModel)
    return captured


@pytest.mark.asyncio
async def test_build_card_uses_deep_prompt_template_when_depth_is_deep(monkeypatch):
    """With depth='deep', the prompt is built from the DEEP_CARD_PROMPT template (in-depth learning instructions) (T10)."""
    captured = _capture_builder_prompt(monkeypatch)
    issue = make_issue(severity="critical")

    await _REAL_BUILD_CARD(
        issue=issue,
        docs_concept=None,
        docs_example=None,
        docs_recommend=None,
        depth="deep",
        card_type="concept",
    )

    assert len(captured) == 1
    assert "심화 학습용" in captured[0]
    assert "빠른 확인용" not in captured[0]


@pytest.mark.asyncio
async def test_build_card_uses_quick_prompt_template_when_depth_is_quick(monkeypatch):
    """With depth='quick', the prompt is built from the QUICK_CARD_PROMPT template (concise summary instructions) (T10)."""
    captured = _capture_builder_prompt(monkeypatch)
    issue = make_issue(severity="low")

    await _REAL_BUILD_CARD(
        issue=issue,
        docs_concept=None,
        docs_example=None,
        docs_recommend=None,
        depth="quick",
        card_type="concept",
    )

    assert len(captured) == 1
    assert "빠른 확인용" in captured[0]
    assert "심화 학습용" not in captured[0]


@pytest.mark.asyncio
async def test_build_card_includes_curator_guidance_when_provided(monkeypatch):
    """When curator_instruction (D22) is given, focus/analogy/key_points are included in the prompt as extra instructions (T14/D23, additive)."""
    captured = _capture_builder_prompt(monkeypatch)
    issue = make_issue()

    await _REAL_BUILD_CARD(
        issue=issue,
        docs_concept=None,
        docs_example=None,
        docs_recommend=None,
        depth="deep",
        card_type="concept",
        curator_instruction=FIXED_CURATOR_INSTRUCTION,
    )

    assert FIXED_CURATOR_INSTRUCTION["focus"] in captured[0]
    assert FIXED_CURATOR_INSTRUCTION["analogy"] in captured[0]
    assert FIXED_CURATOR_INSTRUCTION["key_points"][0] in captured[0]


@pytest.mark.asyncio
async def test_build_card_without_curator_instruction_omits_curator_guidance(monkeypatch):
    """Without curator_instruction (existing calls — backward compatible), the prompt is built without Curator instructions (T14/D23, additive)."""
    captured = _capture_builder_prompt(monkeypatch)
    issue = make_issue()

    await _REAL_BUILD_CARD(
        issue=issue,
        docs_concept=None,
        docs_example=None,
        docs_recommend=None,
        depth="deep",
        card_type="concept",
    )

    assert FIXED_CURATOR_INSTRUCTION["focus"] not in captured[0]
    assert "Curator 지시" not in captured[0]


@pytest.mark.asyncio
async def test_build_card_includes_code_context_and_sub_category(monkeypatch):
    """Includes code_context/sub_category in the Builder prompt so they inform the generation of after_code etc. (additive)."""
    captured = _capture_builder_prompt(monkeypatch)
    issue = make_issue()

    await _REAL_BUILD_CARD(
        issue=issue,
        docs_concept=None,
        docs_example=None,
        docs_recommend=None,
        depth="deep",
        card_type="concept",
    )

    assert issue.code_context in captured[0]
    assert issue.sub_category in captured[0]


@pytest.mark.asyncio
async def test_build_card_with_null_code_context_and_sub_category_uses_placeholder(monkeypatch):
    """A null code_context/sub_category is replaced with the "(없음)" placeholder (additive)."""
    captured = _capture_builder_prompt(monkeypatch)
    issue = make_issue(code_context=None, sub_category=None)

    await _REAL_BUILD_CARD(
        issue=issue,
        docs_concept=None,
        docs_example=None,
        docs_recommend=None,
        depth="deep",
        card_type="concept",
    )

    assert "(없음)" in captured[0]


@pytest.mark.asyncio
async def test_build_card_prompt_instructs_learning_recommendations_tied_to_code_pattern(monkeypatch):
    """The learning_recommendations instruction must ask the Builder to tie its recommendations to specific
    methods/patterns in the reviewed code — this reduces the problem of two issues with the same keyword/sub_category
    but different code getting almost identical learning recommendations."""
    captured = _capture_builder_prompt(monkeypatch)
    issue = make_issue()

    await _REAL_BUILD_CARD(
        issue=issue,
        docs_concept=None,
        docs_example=None,
        docs_recommend=None,
        depth="deep",
        card_type="code_fix",
    )

    assert "리뷰 대상 코드의 구체적인 문제(예: 어떤 메서드/패턴을 썼는지)와 연결해서 추천해줘" in captured[0]


@pytest.mark.asyncio
async def test_build_card_raises_timeout_error_when_gemini_hangs(monkeypatch):
    """If the Gemini call hangs without a response, raises TimeoutError after GEMINI_TIMEOUT_SECONDS — for the same
    reason as curator_agent: otherwise the background task (_run_card_generation) hangs without an exception and the plan
    stays in status='running' forever with error_message=None (a bug that actually happened during regeneration)."""
    monkeypatch.setattr(learn_pipeline, "GEMINI_TIMEOUT_SECONDS", 0.05)

    class HangingGenerativeModel:
        def __init__(self, *_args, **_kwargs):
            pass

        async def generate_content_async(self, _prompt, **_kwargs):
            await asyncio.sleep(10)

    monkeypatch.setattr(learn_pipeline.genai, "GenerativeModel", HangingGenerativeModel)
    issue = make_issue()

    with pytest.raises(TimeoutError):
        await _REAL_BUILD_CARD(
            issue=issue,
            docs_concept=None,
            docs_example=None,
            docs_recommend=None,
            depth="quick",
            card_type="concept",
        )


@pytest.mark.parametrize(
    ("faithfulness_score", "relevancy_score", "expected_reason"),
    [
        (0.9, 0.9, None),
        (0.5, 0.9, "low_faithfulness"),
        (0.9, 0.5, "low_relevancy"),
        (0.5, 0.5, "low_faithfulness"),  # Low faithfulness takes priority over relevancy
    ],
)
def test_ragas_reason_classifies_failure_cause(faithfulness_score, relevancy_score, expected_reason):
    """_ragas_reason — classifies low faithfulness ahead of low relevancy (T12/D14, used to branch the D26 retry hint)."""
    assert learn_pipeline._ragas_reason(faithfulness_score, relevancy_score) == expected_reason


@pytest.mark.asyncio
async def test_ragas_eval_scores_faithfulness_and_relevancy_concurrently():
    """ragas_eval() must run the faithfulness/answer_relevancy scoring concurrently with asyncio.gather (latency optimization).

    With each scoring mocked to take DELAY seconds, sequential execution takes ~2*DELAY seconds and parallel ~DELAY seconds.
    """
    # The local imports in ragas_eval() (ragas/langchain_google_genai etc.) take tens of seconds on first load,
    # which would hide the DELAY difference if measured — so import them beforehand to cache them before the timer starts.
    import ragas.embeddings  # noqa: F401
    import ragas.llms  # noqa: F401
    import ragas.metrics  # noqa: F401
    import langchain_google_genai  # noqa: F401

    DELAY = 0.1

    async def slow_score(_sample):
        await asyncio.sleep(DELAY)
        return 0.9

    with (
        patch("ragas.metrics.faithfulness") as mock_faithfulness,
        patch("ragas.metrics.answer_relevancy") as mock_relevancy,
        patch("ragas.llms.LangchainLLMWrapper"),
        patch("ragas.embeddings.LangchainEmbeddingsWrapper"),
        patch("langchain_google_genai.ChatGoogleGenerativeAI"),
        patch("langchain_google_genai.GoogleGenerativeAIEmbeddings"),
    ):
        mock_faithfulness.single_turn_ascore = AsyncMock(side_effect=slow_score)
        mock_relevancy.single_turn_ascore = AsyncMock(side_effect=slow_score)

        start = asyncio.get_event_loop().time()
        result = await _REAL_RAGAS_EVAL({"explanation": "exp", "core_summary": "sum"}, [make_doc("doc")])
        elapsed = asyncio.get_event_loop().time() - start

    assert result == {"passed": True, "reason": None}
    assert elapsed < DELAY * 1.5  # Parallel takes ~DELAY seconds; sequential takes ~2*DELAY seconds and exceeds 1.5*DELAY


@pytest.mark.asyncio
async def test_ragas_eval_raises_timeout_error_when_judge_llm_hangs(monkeypatch):
    """If the RAGAS judge LLM (faithfulness/answer_relevancy) call hangs without a response, TimeoutError must be raised
    after GEMINI_TIMEOUT_SECONDS — for the same reason as build_card: otherwise it waits for AgentHarness's 360-second
    timeout (GEMINI_TIMEOUT_SECONDS*2*3) and is then left in status='failed' with error_message=''
    (a bug that actually happened during regeneration)."""
    import ragas.embeddings  # noqa: F401
    import ragas.llms  # noqa: F401
    import ragas.metrics  # noqa: F401
    import langchain_google_genai  # noqa: F401

    monkeypatch.setattr(learn_pipeline, "GEMINI_TIMEOUT_SECONDS", 0.05)

    async def hanging_score(_sample):
        await asyncio.sleep(10)
        return 0.9

    with (
        patch("ragas.metrics.faithfulness") as mock_faithfulness,
        patch("ragas.metrics.answer_relevancy") as mock_relevancy,
        patch("ragas.llms.LangchainLLMWrapper"),
        patch("ragas.embeddings.LangchainEmbeddingsWrapper"),
        patch("langchain_google_genai.ChatGoogleGenerativeAI"),
        patch("langchain_google_genai.GoogleGenerativeAIEmbeddings"),
    ):
        mock_faithfulness.single_turn_ascore = AsyncMock(side_effect=hanging_score)
        mock_relevancy.single_turn_ascore = AsyncMock(side_effect=hanging_score)

        with pytest.raises(TimeoutError):
            await _REAL_RAGAS_EVAL({"explanation": "exp", "core_summary": "sum"}, [make_doc("doc")])


def test_format_docs_includes_parent_content_as_context():
    """_format_docs also includes each document's parent_content (parent chunk context) to give the Builder
    broader context (RAG search gap backlog — precise Child search + Parent context)."""
    docs = [{"content": "child text", "metadata": {}, "similarity": 0.9, "parent_content": "parent context"}]

    formatted = learn_pipeline._format_docs(docs)

    assert "child text" in formatted
    assert "parent context" in formatted


def test_format_docs_without_parent_content_unchanged():
    """Documents without parent_content (existing behavior) include only the child content."""
    formatted = learn_pipeline._format_docs([make_doc("child only")])

    assert formatted == "- child only"


@pytest.mark.asyncio
async def test_ragas_eval_retrieved_contexts_includes_parent_content():
    """retrieved_contexts in ragas_eval() also includes each document's parent_content, so faithfulness is
    evaluated on the same context that was given to build_card (RAG search gap backlog)."""
    docs = [
        {"content": "child1", "metadata": {}, "similarity": 0.9, "parent_content": "parent1"},
        {"content": "child2", "metadata": {}, "similarity": 0.8, "parent_content": None},
    ]

    async def fake_score(_sample):
        return 0.9

    with (
        patch("ragas.SingleTurnSample") as mock_sample_cls,
        patch("ragas.metrics.faithfulness") as mock_faithfulness,
        patch("ragas.metrics.answer_relevancy") as mock_relevancy,
        patch("ragas.llms.LangchainLLMWrapper"),
        patch("ragas.embeddings.LangchainEmbeddingsWrapper"),
        patch("langchain_google_genai.ChatGoogleGenerativeAI"),
        patch("langchain_google_genai.GoogleGenerativeAIEmbeddings"),
    ):
        mock_faithfulness.single_turn_ascore = AsyncMock(side_effect=fake_score)
        mock_relevancy.single_turn_ascore = AsyncMock(side_effect=fake_score)

        await _REAL_RAGAS_EVAL({"explanation": "exp", "core_summary": "sum"}, docs)

    assert mock_sample_cls.call_args.kwargs["retrieved_contexts"] == ["child1", "parent1", "child2"]


@pytest.mark.asyncio
async def test_ragas_all_3_fail_triggers_llm_fallback(
    mock_ragas_eval, mock_fallback_card, mock_build_card, mock_curator_agent
):
    """If the RAGAS evaluation fails all 3 times, the card is replaced by fallback_card() and llm_fallback=True (T3).

    After the 3rd failure there are no more retries, so curator_agent is not called again —
    1 initial call + 2 retries after the 1st and 2nd failures = 3 in total (T13/D26)."""
    mock_ragas_eval.side_effect = [
        dict(FAILED_RESULT_LOW_FAITHFULNESS),
        dict(FAILED_RESULT_LOW_FAITHFULNESS),
        dict(FAILED_RESULT_LOW_FAITHFULNESS),
    ]
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
        [make_doc("retry1 security_guide doc 1"), make_doc("retry1 security_guide doc 2")],
        [make_doc("retry1 coding_convention doc 1"), make_doc("retry1 coding_convention doc 2")],
        [make_doc("retry1 learning_resource doc 1"), make_doc("retry1 learning_resource doc 2")],
        [make_doc("retry2 security_guide doc 1"), make_doc("retry2 security_guide doc 2")],
        [make_doc("retry2 coding_convention doc 1"), make_doc("retry2 coding_convention doc 2")],
        [make_doc("retry2 learning_resource doc 1"), make_doc("retry2 learning_resource doc 2")],
    ])

    plan = await learn_pipeline.generate_card(issue, adapter)

    assert mock_ragas_eval.await_count == 3
    assert mock_build_card.await_count == 3
    assert mock_curator_agent.call_count == 3  # 1 initial call + 2 retries after the 1st and 2nd failures
    mock_fallback_card.assert_awaited_once()
    assert plan.status == "completed"
    assert plan.llm_fallback is True
    assert plan.card_content["explanation"] == FALLBACK_CARD["explanation"]
    assert plan.card_content["before_code"] == issue.code_snippet
    assert plan.ragas_reason == "low_faithfulness"  # Records why the last attempt failed (T12)


@pytest.mark.asyncio
async def test_ragas_passes_after_retry_stops_loop(
    mock_ragas_eval, mock_fallback_card, mock_build_card, mock_curator_agent
):
    """If the RAGAS evaluation passes on the 2nd attempt, the loop stops immediately and fallback is not called (T3)."""
    mock_ragas_eval.side_effect = [dict(FAILED_RESULT_LOW_FAITHFULNESS), dict(PASSED_RESULT)]
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
        [make_doc("retry security_guide doc 1"), make_doc("retry security_guide doc 2")],
        [make_doc("retry coding_convention doc 1"), make_doc("retry coding_convention doc 2")],
        [make_doc("retry learning_resource doc 1"), make_doc("retry learning_resource doc 2")],
    ])

    plan = await learn_pipeline.generate_card(issue, adapter)

    assert mock_ragas_eval.await_count == 2
    assert mock_build_card.await_count == 2
    assert mock_curator_agent.call_count == 2  # 1 initial call + 1 retry after the 1st failure
    mock_fallback_card.assert_not_awaited()
    assert plan.llm_fallback is False
    assert plan.ragas_reason is None  # The reason of the last (passing) attempt is None (T12)


@pytest.mark.asyncio
async def test_ragas_eval_timeout_breaks_immediately_and_uses_rag_grounded_card_without_fallback(
    mock_ragas_eval, mock_fallback_card, mock_build_card, mock_curator_agent
):
    """If the RAGAS judge LLM times out (TimeoutError), a retry would wait for the same judge call again and probably
    time out again, so unlike low_faithfulness/low_relevancy the loop stops immediately.
    At this point card_content was already built by build_card() from the RAG documents (docs_concept/docs_example/docs_recommend),
    so only the RAGAS check (timeout) is skipped and that result is used as-is.
    fallback_card() (LLM knowledge only, no RAG) is not called, which keeps learning_recommendations
    consistent with the RAG results."""
    mock_ragas_eval.side_effect = [
        TimeoutError("ragas_eval: RAGAS judge LLM 응답 시간 초과 (60s)"),
    ]
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
    ])

    plan = await learn_pipeline.generate_card(issue, adapter)

    assert mock_ragas_eval.await_count == 1
    assert mock_build_card.await_count == 1
    assert mock_curator_agent.call_count == 1  # No retry — no extra curator_agent call
    mock_fallback_card.assert_not_awaited()
    assert plan.status == "completed"
    assert plan.llm_fallback is False
    assert plan.card_content["explanation"] == FIXED_CARD["explanation"]
    assert plan.ragas_reason == "ragas_timeout"
    assert plan.attempt_count == 1


@pytest.mark.asyncio
async def test_ragas_retry_calls_curator_with_narrow_query_hint_on_low_faithfulness(
    mock_ragas_eval, mock_embed_query, mock_curator_agent, mock_build_card
):
    """If the RAGAS evaluation fails with low_faithfulness, curator_agent(hint="narrow_query") is called again
    and RAG is searched again with the new query_fields (T13/D26)."""
    mock_ragas_eval.side_effect = [dict(FAILED_RESULT_LOW_FAITHFULNESS), dict(PASSED_RESULT)]
    mock_curator_agent.side_effect = [dict(FIXED_CURATOR_INSTRUCTION), dict(RETRY_CURATOR_INSTRUCTION)]
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
        [make_doc("retry security_guide doc 1"), make_doc("retry security_guide doc 2")],
        [make_doc("retry coding_convention doc 1"), make_doc("retry coding_convention doc 2")],
        [make_doc("retry learning_resource doc 1"), make_doc("retry learning_resource doc 2")],
    ])

    await learn_pipeline.generate_card(issue, adapter)

    assert mock_curator_agent.call_args_list[0].kwargs.get("hint") is None  # The initial call has no hint
    assert mock_curator_agent.call_args_list[1].kwargs["hint"] == "narrow_query"

    retry_query_fields = RETRY_CURATOR_INSTRUCTION["query_fields"]
    called_texts = [call.args[0] for call in mock_embed_query.await_args_list]
    assert called_texts[3:] == [
        retry_query_fields["보안"],
        retry_query_fields["코딩컨벤션"],
        retry_query_fields["코드성능검증"],
    ]


@pytest.mark.asyncio
async def test_ragas_retry_calls_curator_with_change_framing_hint_on_low_relevancy(
    mock_ragas_eval, mock_embed_query, mock_curator_agent, mock_build_card
):
    """If the RAGAS evaluation fails with low_relevancy, curator_agent(hint="change_framing") is called again
    and RAG is searched again with the new query_fields (T13/D26)."""
    mock_ragas_eval.side_effect = [dict(FAILED_RESULT_LOW_RELEVANCY), dict(PASSED_RESULT)]
    mock_curator_agent.side_effect = [dict(FIXED_CURATOR_INSTRUCTION), dict(RETRY_CURATOR_INSTRUCTION)]
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
        [make_doc("retry security_guide doc 1"), make_doc("retry security_guide doc 2")],
        [make_doc("retry coding_convention doc 1"), make_doc("retry coding_convention doc 2")],
        [make_doc("retry learning_resource doc 1"), make_doc("retry learning_resource doc 2")],
    ])

    await learn_pipeline.generate_card(issue, adapter)

    assert mock_curator_agent.call_args_list[0].kwargs.get("hint") is None  # The initial call has no hint
    assert mock_curator_agent.call_args_list[1].kwargs["hint"] == "change_framing"

    retry_query_fields = RETRY_CURATOR_INSTRUCTION["query_fields"]
    called_texts = [call.args[0] for call in mock_embed_query.await_args_list]
    assert called_texts[3:] == [
        retry_query_fields["보안"],
        retry_query_fields["코딩컨벤션"],
        retry_query_fields["코드성능검증"],
    ]


@pytest.mark.asyncio
async def test_generate_card_passes_retried_curator_instruction_to_build_card(
    mock_ragas_eval, mock_embed_query, mock_curator_agent, mock_build_card
):
    """When a RAGAS retry updates curator_instruction, the next build_card call receives the updated
    curator_instruction (T14/D23, additive)."""
    mock_ragas_eval.side_effect = [dict(FAILED_RESULT_LOW_FAITHFULNESS), dict(PASSED_RESULT)]
    mock_curator_agent.side_effect = [dict(FIXED_CURATOR_INSTRUCTION), dict(RETRY_CURATOR_INSTRUCTION)]
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
        [make_doc("retry security_guide doc 1"), make_doc("retry security_guide doc 2")],
        [make_doc("retry coding_convention doc 1"), make_doc("retry coding_convention doc 2")],
        [make_doc("retry learning_resource doc 1"), make_doc("retry learning_resource doc 2")],
    ])

    await learn_pipeline.generate_card(issue, adapter)

    assert mock_build_card.call_args_list[0].kwargs["curator_instruction"] == FIXED_CURATOR_INSTRUCTION
    assert mock_build_card.call_args_list[1].kwargs["curator_instruction"] == RETRY_CURATOR_INSTRUCTION


@pytest.mark.asyncio
async def test_generate_card_passes_curator_instruction_to_fallback_card(
    mock_ragas_eval, mock_fallback_card, mock_build_card, mock_curator_agent
):
    """The last curator_instruction is also passed when all 3 RAGAS attempts fail and fallback_card() is used (T14/D23, additive)."""
    mock_ragas_eval.side_effect = [
        dict(FAILED_RESULT_LOW_FAITHFULNESS),
        dict(FAILED_RESULT_LOW_FAITHFULNESS),
        dict(FAILED_RESULT_LOW_FAITHFULNESS),
    ]
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
        [make_doc("retry1 security_guide doc 1"), make_doc("retry1 security_guide doc 2")],
        [make_doc("retry1 coding_convention doc 1"), make_doc("retry1 coding_convention doc 2")],
        [make_doc("retry1 learning_resource doc 1"), make_doc("retry1 learning_resource doc 2")],
        [make_doc("retry2 security_guide doc 1"), make_doc("retry2 security_guide doc 2")],
        [make_doc("retry2 coding_convention doc 1"), make_doc("retry2 coding_convention doc 2")],
        [make_doc("retry2 learning_resource doc 1"), make_doc("retry2 learning_resource doc 2")],
    ])

    await learn_pipeline.generate_card(issue, adapter)

    assert mock_fallback_card.call_args.kwargs["curator_instruction"] == FIXED_CURATOR_INSTRUCTION


@pytest.mark.asyncio
async def test_generate_card_records_attempt_count_1_on_first_try_success(mock_curator_agent):
    """If RAGAS passes on the 1st attempt, attempt_count=1 and curator_instruction records the initial Curator instruction (T16)."""
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
    ])

    plan = await learn_pipeline.generate_card(issue, adapter)

    assert plan.attempt_count == 1
    assert plan.curator_instruction == FIXED_CURATOR_INSTRUCTION


@pytest.mark.asyncio
async def test_generate_card_records_attempt_count_2_after_one_retry(
    mock_ragas_eval, mock_embed_query, mock_curator_agent, mock_build_card
):
    """If RAGAS passes on the 2nd attempt, attempt_count=2 and curator_instruction records the instruction updated by the retry (T16)."""
    mock_ragas_eval.side_effect = [dict(FAILED_RESULT_LOW_FAITHFULNESS), dict(PASSED_RESULT)]
    mock_curator_agent.side_effect = [dict(FIXED_CURATOR_INSTRUCTION), dict(RETRY_CURATOR_INSTRUCTION)]
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
        [make_doc("retry security_guide doc 1"), make_doc("retry security_guide doc 2")],
        [make_doc("retry coding_convention doc 1"), make_doc("retry coding_convention doc 2")],
        [make_doc("retry learning_resource doc 1"), make_doc("retry learning_resource doc 2")],
    ])

    plan = await learn_pipeline.generate_card(issue, adapter)

    assert plan.attempt_count == 2
    assert plan.curator_instruction == RETRY_CURATOR_INSTRUCTION


@pytest.mark.asyncio
async def test_generate_card_records_attempt_count_3_on_fallback_after_3_failures(
    mock_ragas_eval, mock_fallback_card, mock_build_card, mock_curator_agent
):
    """If RAGAS fails all 3 times and fallback_card is used instead, attempt_count=3 is recorded (T16)."""
    mock_ragas_eval.side_effect = [
        dict(FAILED_RESULT_LOW_FAITHFULNESS),
        dict(FAILED_RESULT_LOW_FAITHFULNESS),
        dict(FAILED_RESULT_LOW_FAITHFULNESS),
    ]
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
        [make_doc("retry1 security_guide doc 1"), make_doc("retry1 security_guide doc 2")],
        [make_doc("retry1 coding_convention doc 1"), make_doc("retry1 coding_convention doc 2")],
        [make_doc("retry1 learning_resource doc 1"), make_doc("retry1 learning_resource doc 2")],
        [make_doc("retry2 security_guide doc 1"), make_doc("retry2 security_guide doc 2")],
        [make_doc("retry2 coding_convention doc 1"), make_doc("retry2 coding_convention doc 2")],
        [make_doc("retry2 learning_resource doc 1"), make_doc("retry2 learning_resource doc 2")],
    ])

    plan = await learn_pipeline.generate_card(issue, adapter)

    assert plan.attempt_count == 3


@pytest.mark.asyncio
async def test_generate_card_records_attempt_count_0_on_embed_query_timeout(mock_embed_query, mock_curator_agent):
    """If an embed_query timeout means build_card is never attempted, attempt_count=0 and curator_instruction
    records the initial Curator instruction that was made before the timeout (T16)."""
    mock_embed_query.side_effect = httpx.TimeoutException("Ollama embedding request timed out")
    issue = make_issue()
    adapter = FakeAdapter([])

    plan = await learn_pipeline.generate_card(issue, adapter)

    assert plan.attempt_count == 0
    assert plan.curator_instruction == FIXED_CURATOR_INSTRUCTION


@pytest.mark.asyncio
async def test_docs_none_skips_ragas_and_sets_llm_fallback(mock_ragas_eval, mock_fallback_card, mock_build_card):
    """If there are no RAG results and llm_fallback=True, the RAGAS evaluation itself is skipped (D4/D30)."""
    issue = make_issue()
    adapter = FakeAdapter([
        [],  # security_guide 1st → 0 results
        [],  # Retry (category=None) → still 0 results → docs_concept=None
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
    ])

    plan = await learn_pipeline.generate_card(issue, adapter)

    mock_ragas_eval.assert_not_awaited()
    mock_fallback_card.assert_not_awaited()
    mock_build_card.assert_awaited_once()
    assert plan.llm_fallback is True
    assert plan.status == "completed"
    assert plan.ragas_reason is None  # RAGAS not run (T12)


@pytest.mark.asyncio
async def test_build_card_exception_returns_failed_plan_with_error_message(mock_build_card):
    """If build_card() raises an exception (Gemini API error, JSON parsing failure etc.), status='failed' is recorded (T6)."""
    mock_build_card.side_effect = Exception("Gemini API 오류: 429 rate limit exceeded")
    issue = make_issue()
    adapter = FakeAdapter([
        [],  # security_guide 1st → 0 results
        [],  # Retry (category=None) → 0 results → docs_concept=None → llm_fallback=True (the single build_card call path)
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
    ])

    plan = await learn_pipeline.generate_card(issue, adapter)

    assert plan.status == "failed"
    assert plan.llm_fallback is False
    assert plan.error_message is not None
    assert "Gemini API 오류" in plan.error_message
    assert plan.card_content is None


@pytest.mark.asyncio
async def test_fallback_card_exception_returns_failed_plan_with_error_message(
    mock_ragas_eval, mock_fallback_card, mock_build_card
):
    """If even fallback_card(), the last safety net after 3 RAGAS failures, raises an exception, status='failed' is recorded (T6)."""
    mock_ragas_eval.side_effect = [dict(FAILED_RESULT), dict(FAILED_RESULT), dict(FAILED_RESULT)]
    mock_fallback_card.side_effect = Exception("Gemini API 오류: 503 service unavailable")
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
        [make_doc("retry1 security_guide doc 1"), make_doc("retry1 security_guide doc 2")],
        [make_doc("retry1 coding_convention doc 1"), make_doc("retry1 coding_convention doc 2")],
        [make_doc("retry1 learning_resource doc 1"), make_doc("retry1 learning_resource doc 2")],
        [make_doc("retry2 security_guide doc 1"), make_doc("retry2 security_guide doc 2")],
        [make_doc("retry2 coding_convention doc 1"), make_doc("retry2 coding_convention doc 2")],
        [make_doc("retry2 learning_resource doc 1"), make_doc("retry2 learning_resource doc 2")],
    ])

    plan = await learn_pipeline.generate_card(issue, adapter)

    assert mock_build_card.await_count == 3  # Enters the fallback path only after all 3 RAGAS attempts fail
    assert plan.status == "failed"
    assert plan.llm_fallback is False
    assert plan.error_message is not None
    assert "503" in plan.error_message
    assert plan.card_content is None


@pytest.mark.asyncio
async def test_skip_ragas_eval_flag_bypasses_loop(monkeypatch, mock_ragas_eval, mock_fallback_card, mock_build_card):
    """With SKIP_RAGAS_EVAL=true, the RAGAS loop is skipped even when there are enough RAG results (our own cost-control flag)."""
    monkeypatch.setenv("SKIP_RAGAS_EVAL", "true")
    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("security_guide doc 1"), make_doc("security_guide doc 2")],
        [make_doc("coding_convention doc 1"), make_doc("coding_convention doc 2")],
        [make_doc("learning_resource doc 1"), make_doc("learning_resource doc 2")],
    ])

    plan = await learn_pipeline.generate_card(issue, adapter)

    mock_ragas_eval.assert_not_awaited()
    mock_fallback_card.assert_not_awaited()
    mock_build_card.assert_awaited_once()
    assert plan.llm_fallback is False
    assert plan.status == "completed"
    assert plan.ragas_reason is None  # RAGAS not run (T12)


@pytest.mark.asyncio
async def test_generate_card_propagates_trace_id_to_nested_traceable_calls(
    mock_curator_agent, mock_build_card, mock_ragas_eval, mock_embed_query, mock_fallback_card
):
    """When generate_card receives config={"metadata": {"trace_id": ...}} (injected by AgentHarness.run()) —
    it propagates through tracing_context, so the same trace_id is recorded in the LangSmith run metadata of the
    @traceable functions called inside (curator_agent etc.). In LangSmith, the whole card generation process
    (Curator decision/RAG search/card generation/RAGAS evaluation) can then be filtered as one group by trace_id."""
    captured_metadata: dict = {}

    @traceable(name="curator_agent")
    async def traced_curator_agent(**kwargs):
        run = get_current_run_tree()
        captured_metadata.update(run.extra.get("metadata", {}) if run else {})
        return dict(FIXED_CURATOR_INSTRUCTION)

    mock_curator_agent.side_effect = traced_curator_agent

    issue = make_issue()
    adapter = FakeAdapter([
        [make_doc("d1"), make_doc("d2")],
        [make_doc("d3"), make_doc("d4")],
        [make_doc("d5"), make_doc("d6")],
    ])
    config = {"metadata": {"trace_id": "pr_abc_generate_card_a1b2", "agent_name": "generate_card"}}

    fake_client = MagicMock()
    with tracing_context(enabled=True, client=fake_client):
        plan = await learn_pipeline.generate_card(issue, adapter, config=config)

    assert plan.status == "completed"
    assert captured_metadata.get("trace_id") == "pr_abc_generate_card_a1b2"
