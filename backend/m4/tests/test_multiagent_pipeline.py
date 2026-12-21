"""T15 — Phase 2 multi-agent pipeline integration tests (checks real links between modules; mocks only at the external API boundary).

The existing test_pipeline.py/test_curator_agent.py/test_routes.py are unit tests that mock curator_agent/build_card/
embed_query/rag_search/ragas_eval/fallback_card at the function level, so they do not verify
"whether the modules actually work together". This file mocks only genai.GenerativeModel and
embed_query (Ollama HTTP) and runs the rest of the real code path
(curator_agent → _embed_query_fields → rag_search → build_card → ragas_eval →
D26 retry → _run_card_generation) as-is: a regression safety net that catches integration-point bugs
such as Bug A (Gemini timeout) and Bug B (empty embedding).

User journeys:
  As the Phase 2 learning pipeline, I want curator_agent → embed_query/rag_search →
  build_card → ragas_eval (including the D26 retry) to be actually connected and working, so that
  personalized learning cards are generated end to end for each developer.

  As the background task(_run_card_generation), even if an external LLM/embedding call hangs or returns
  an empty value, the plan must end as 'completed' or 'failed' and never stay stuck in 'running'
  (where Bugs A/B actually occurred).
"""

import asyncio
import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from app.api import routes
from app.kms.search_adapter import PgvectorAdapter, SearchAdapter
from app.models.curriculum_plan import CurriculumPlan
from app.models.review_issue import ReviewIssue
from app.pipeline import curator_agent as curator_agent_module
from app.pipeline import learn_pipeline
from app.pipeline.learn_pipeline import generate_card


def make_issue(**overrides) -> ReviewIssue:
    defaults = dict(
        id=uuid.uuid4(),
        user_id=None,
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


def _docs(category: str) -> list[dict]:
    return [
        {"content": f"{category} 참고 문서 1", "metadata": {"category": category}},
        {"content": f"{category} 참고 문서 2", "metadata": {"category": category}},
    ]


DOCS_BY_CATEGORY = {
    "보안": _docs("보안"),
    "코딩컨벤션": _docs("코딩컨벤션"),
    "코드성능검증": _docs("코드성능검증"),
}

FIXED_CURATOR_INSTRUCTION = {
    "depth": "deep",
    "focus": "파라미터 바인딩 vs 문자열 포매팅의 차이",
    "analogy": "마스터키 틀에 맞춰 키를 깎는 비유",
    "key_points": ["사용자 입력은 절대 쿼리 문자열에 직접 삽입하지 않는다"],
    "card_type": "code_fix",
    "query_fields": {
        "보안": "SQL Injection 방지 가이드",
        "코딩컨벤션": "파라미터 바인딩 코딩 컨벤션",
        "코드성능검증": "SQL Injection 학습 자료 추천",
    },
}

# New query_fields that curator_agent returns on a D26 narrow_query retry (the lengths must differ from FIXED
# so that _fake_embed_query produces different embeddings and a re-search can be detected)
RETRY_CURATOR_INSTRUCTION = {
    "depth": "deep",
    "focus": "더 좁은 초점 — 파라미터 바인딩 구현 세부사항",
    "analogy": "자물쇠에 맞는 열쇠를 매번 새로 깎는 비유",
    "key_points": ["prepared statement를 사용한다"],
    "card_type": "code_fix",
    "query_fields": {
        "보안": "SQL Injection 파라미터 바인딩 OWASP 가이드 상세",
        "코딩컨벤션": "Python SQLAlchemy 파라미터 바인딩 베스트 프랙티스 예시 모음",
        "코드성능검증": "SQL Injection 방지 테스트 코드 예시와 단위 테스트 모음",
    },
}

FIXED_CARD = {
    "explanation": "이 코드는 사용자 입력을 SQL 쿼리 문자열에 직접 삽입해 SQL Injection에 취약하다.",
    "why_dangerous": "공격자가 임의의 SQL을 실행해 DB 전체를 탈취하거나 변조할 수 있다.",
    "core_summary": "파라미터 바인딩을 사용해 사용자 입력과 쿼리를 분리하라.",
    "after_code": (
        "def search_products(keyword):\n"
        '    query = "SELECT * FROM products WHERE name LIKE %s"\n'
        "    return db.execute(query, (f'%{keyword}%',))"
    ),
    "learning_recommendations": [
        {"title": "SQL Injection 방지", "description": "파라미터 바인딩을 사용한다"},
    ],
}


def _is_curator_prompt(prompt: str) -> bool:
    """Distinguishes it from the builder prompt by "큐레이터", which appears only in the curator_agent prompt (CURATOR_PROMPT)."""
    return "큐레이터" in prompt


def _make_fake_model(curator_instructions: list[dict], builder_cards: list[dict]):
    """Replaces genai.GenerativeModel — tells curator/builder prompts apart and returns the responses in order.

    curator_agent_module.genai and learn_pipeline.genai point to the same google.generativeai module
    object, so monkeypatching genai.GenerativeModel once applies to the calls from both curator_agent()
    and build_card().
    """
    captured: list[str] = []
    calls = {"curator": 0, "builder": 0}

    class FakeGenerativeModel:
        def __init__(self, *_args, **_kwargs):
            pass

        async def generate_content_async(self, prompt, **_kwargs):
            captured.append(prompt)
            if _is_curator_prompt(prompt):
                idx = min(calls["curator"], len(curator_instructions) - 1)
                calls["curator"] += 1
                return SimpleNamespace(text=json.dumps(curator_instructions[idx]))
            idx = min(calls["builder"], len(builder_cards) - 1)
            calls["builder"] += 1
            return SimpleNamespace(text=json.dumps(builder_cards[idx]))

    return FakeGenerativeModel, captured


async def _fake_embed_query(text: str) -> list[float]:
    """Test double for the Ollama bge-m3 embed_query — returns an empty list for an empty string (reproduces Bug B),
    otherwise a vector based on text length so that results can be told apart."""
    if not text:
        return []
    return [float(len(text))] * 4


class FakeAdapter(SearchAdapter):
    """SearchAdapter (D33) test double — returns fixed documents per category without a DB and records the calls (embedding, category)."""

    def __init__(self, docs_by_category: dict[str, list[dict]]):
        self._docs_by_category = docs_by_category
        self.calls: list[tuple[tuple[float, ...], str | None]] = []

    async def search(self, embedding, category=None, limit=3):
        self.calls.append((tuple(embedding), category))
        return list(self._docs_by_category.get(category, []))


# ---------------------------------------------------------------------------
# generate_card() — real connection of curator_agent ↔ embed_query/rag_search ↔ build_card
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_generate_card_happy_path_wires_curator_search_and_builder(monkeypatch):
    """curator_agent → embed_query/rag_search(FakeAdapter) → build_card are actually connected and
    produce a CurriculumPlan with status='completed' (the evaluation loop is skipped with SKIP_RAGAS_EVAL)."""
    FakeModel, prompts = _make_fake_model(
        curator_instructions=[FIXED_CURATOR_INSTRUCTION],
        builder_cards=[FIXED_CARD],
    )
    monkeypatch.setattr(curator_agent_module.genai, "GenerativeModel", FakeModel)
    monkeypatch.setattr(learn_pipeline, "embed_query", _fake_embed_query)
    monkeypatch.setenv("SKIP_RAGAS_EVAL", "true")

    adapter = FakeAdapter(DOCS_BY_CATEGORY)
    issue = make_issue()

    plan = await generate_card(issue, adapter)

    assert plan.status == "completed"
    assert plan.llm_fallback is False
    assert plan.error_message is None
    assert plan.card_content["core_summary"] == FIXED_CARD["core_summary"]
    assert plan.card_content["before_code"] == issue.code_snippet
    assert plan.card_content["header"]["keyword"] == issue.keyword

    # The 3 RAG searches are actually called with the query_fields chosen by curator_agent (D22/T13)
    assert {category for _, category in adapter.calls} == {"보안", "코딩컨벤션", "코드성능검증"}

    # The focus of curator_instruction (T14/D23) actually reaches the build_card prompt
    builder_prompt = next(p for p in prompts if not _is_curator_prompt(p))
    assert FIXED_CURATOR_INSTRUCTION["focus"] in builder_prompt


@pytest.mark.asyncio
async def test_generate_card_d26_retry_recalls_curator_and_researches_with_new_query_fields(monkeypatch):
    """When ragas_eval fails with low_faithfulness, curator_agent is called again with the narrow_query hint (D26),
    and embed_query/rag_search run again with the new query_fields (real T13/T14 connection)."""
    FakeModel, prompts = _make_fake_model(
        curator_instructions=[FIXED_CURATOR_INSTRUCTION, RETRY_CURATOR_INSTRUCTION],
        builder_cards=[FIXED_CARD],
    )
    monkeypatch.setattr(curator_agent_module.genai, "GenerativeModel", FakeModel)
    monkeypatch.setattr(learn_pipeline, "embed_query", _fake_embed_query)

    ragas_results = iter(
        [
            {"passed": False, "reason": "low_faithfulness"},
            {"passed": True, "reason": None},
        ]
    )

    async def fake_ragas_eval(card, docs):
        return next(ragas_results)

    monkeypatch.setattr(learn_pipeline, "ragas_eval", fake_ragas_eval)

    adapter = FakeAdapter(DOCS_BY_CATEGORY)
    issue = make_issue()

    plan = await generate_card(issue, adapter)

    assert plan.status == "completed"
    assert plan.ragas_reason is None  # The second attempt passed, so the final reason is None

    curator_prompts = [p for p in prompts if _is_curator_prompt(p)]
    assert len(curator_prompts) == 2
    assert "검색 범위를 좁혀" not in curator_prompts[0]
    assert "검색 범위를 좁혀" in curator_prompts[1]

    # 3 categories × (first search + re-search) = 6 calls; the re-search uses new embeddings from the new query_fields
    assert len(adapter.calls) == 6
    categories_round1 = [category for _, category in adapter.calls[:3]]
    categories_round2 = [category for _, category in adapter.calls[3:]]
    assert categories_round1 == categories_round2 == ["보안", "코딩컨벤션", "코드성능검증"]
    embeddings_round1 = [embedding for embedding, _ in adapter.calls[:3]]
    embeddings_round2 = [embedding for embedding, _ in adapter.calls[3:]]
    assert embeddings_round1 != embeddings_round2


@pytest.mark.asyncio
async def test_generate_card_handles_empty_query_field_embedding_without_db_error(monkeypatch):
    """If one category of curator_instruction.query_fields is an empty string, embed_query("") returns
    embedding=[] (Ollama behavior) — PgvectorAdapter.search() treats this embedding=[] as an empty
    result without asyncpg.exceptions.DataError (Bug B; the unit test is in
    test_search_adapter.py). When "코드성능검증" is empty, D37 makes
    docs_recommend search the "보안" category again with embedding1 (not empty), so
    the empty embedding of embed_query("") is never passed to adapter.search().
    "코드성능검증" (docs_recommend) has no effect on the llm_fallback decision, so generate_card
    completes normally with llm_fallback=False."""
    curator_instruction_with_empty_field = {
        **FIXED_CURATOR_INSTRUCTION,
        "query_fields": {
            "보안": "SQL Injection 방지 가이드",
            "코딩컨벤션": "파라미터 바인딩 코딩 컨벤션",
            "코드성능검증": "",  # When the Curator returns an empty string
        },
    }
    FakeModel, _ = _make_fake_model(
        curator_instructions=[curator_instruction_with_empty_field],
        builder_cards=[FIXED_CARD],
    )
    monkeypatch.setattr(curator_agent_module.genai, "GenerativeModel", FakeModel)
    monkeypatch.setattr(learn_pipeline, "embed_query", _fake_embed_query)
    monkeypatch.setenv("SKIP_RAGAS_EVAL", "true")

    session = AsyncMock()
    session.execute.return_value = SimpleNamespace(
        mappings=lambda: SimpleNamespace(all=lambda: [dict(doc, similarity=0.9) for doc in DOCS_BY_CATEGORY["보안"]])
    )
    adapter = PgvectorAdapter(session)
    issue = make_issue()

    plan = await generate_card(issue, adapter)

    assert plan.status == "completed"
    assert plan.llm_fallback is False  # 코드성능검증 (docs_recommend) has no effect on the llm_fallback decision
    # D37 — "코드성능검증" is empty, so docs_recommend searches "보안" again: 보안 (concept) +
    # 코딩컨벤션 (example) + 보안 (recommend, re-search) = 3 calls. The empty embedding (코드성능검증) is not used
    assert session.execute.call_count == 3


# ---------------------------------------------------------------------------
# _run_card_generation() — applies the result of the real generate_card pipeline to the pending plan
# ---------------------------------------------------------------------------


class _FakeCardSession:
    """Async context manager double for the session_factory() used by `_run_card_generation` (same pattern as test_routes.py)."""

    def __init__(self, plans_by_id):
        self._plans = plans_by_id
        self.commit_count = 0

    async def get(self, _model, plan_id):
        return self._plans.get(plan_id)

    async def execute(self, _stmt):
        return SimpleNamespace(scalar_one=lambda: 0, all=lambda: [])

    async def commit(self):
        self.commit_count += 1

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeEngine:
    async def dispose(self):
        pass


def _patch_card_generation_infra(session, adapter):
    fake_settings = SimpleNamespace(database_url="postgresql://fake")
    return (
        patch("shared.config.get_settings", return_value=fake_settings),
        patch("shared.db.create_engine_from_url", return_value=_FakeEngine()),
        patch("shared.db.create_session_factory", return_value=lambda: session),
        patch.object(routes, "PgvectorAdapter", return_value=adapter),
    )


@pytest.mark.asyncio
async def test_run_card_generation_persists_real_generated_card_onto_plan(monkeypatch):
    """_run_card_generation applies the result of the real generate_card pipeline to the pending plan correctly
    and commits 'completed' + card_content/header/llm_fallback/ragas_reason."""
    FakeModel, _ = _make_fake_model(
        curator_instructions=[FIXED_CURATOR_INSTRUCTION],
        builder_cards=[FIXED_CARD],
    )
    monkeypatch.setattr(curator_agent_module.genai, "GenerativeModel", FakeModel)
    monkeypatch.setattr(learn_pipeline, "embed_query", _fake_embed_query)
    monkeypatch.setenv("SKIP_RAGAS_EVAL", "true")

    plan_id = uuid.uuid4()
    issue = make_issue()
    plan = CurriculumPlan(id=plan_id, issue_id=issue.id, status="pending", llm_fallback=False)
    session = _FakeCardSession({plan_id: plan})
    adapter = FakeAdapter(DOCS_BY_CATEGORY)

    p1, p2, p3, p4 = _patch_card_generation_infra(session, adapter)
    with p1, p2, p3, p4:
        await routes._run_card_generation([(plan_id, issue)])

    assert plan.status == "completed"
    assert plan.llm_fallback is False
    assert plan.error_message is None
    assert plan.card_content["core_summary"] == FIXED_CARD["core_summary"]
    assert plan.card_content["header"]["keyword"] == issue.keyword
    assert plan.ragas_reason is None


@pytest.mark.asyncio
async def test_run_card_generation_marks_plan_failed_when_curator_agent_times_out(monkeypatch):
    """If curator_agent's Gemini call hangs without a response, TimeoutError is raised after GEMINI_TIMEOUT_SECONDS,
    and the exception handling in _generate_one records the plan as 'failed' + a timeout error message
    instead of leaving it stuck in 'running' forever (Bug A, which actually happened during regeneration)."""
    monkeypatch.setattr(curator_agent_module, "GEMINI_TIMEOUT_SECONDS", 0.05)

    class HangingGenerativeModel:
        def __init__(self, *_args, **_kwargs):
            pass

        async def generate_content_async(self, _prompt, **_kwargs):
            await asyncio.sleep(10)

    monkeypatch.setattr(curator_agent_module.genai, "GenerativeModel", HangingGenerativeModel)

    plan_id = uuid.uuid4()
    issue = make_issue()
    plan = CurriculumPlan(id=plan_id, issue_id=issue.id, status="pending", llm_fallback=False)
    session = _FakeCardSession({plan_id: plan})
    adapter = FakeAdapter(DOCS_BY_CATEGORY)

    p1, p2, p3, p4 = _patch_card_generation_infra(session, adapter)
    with p1, p2, p3, p4:
        await routes._run_card_generation([(plan_id, issue)])

    assert plan.status == "failed"
    assert "Gemini 응답 시간 초과" in plan.error_message
