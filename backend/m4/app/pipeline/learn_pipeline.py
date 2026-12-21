"""T2/T3 — learning card generation pipeline: card type routing (D16) + RAG search (D15) + card building + RAGAS evaluation loop (Section 6)."""

import asyncio
import json
import os
import re

import google.generativeai as genai
import httpx
from langsmith import traceable
from langsmith.run_helpers import tracing_context

from app.kms.search_adapter import (
    SearchAdapter,
    build_search1_text,
    embed_query,
    rag_search,
)
from app.models.curriculum_plan import CurriculumPlan
from app.models.review_issue import ReviewIssue
from app.pipeline.curator_agent import GEMINI_TIMEOUT_SECONDS, DeveloperProfile, curator_agent

BUILDER_MODEL_NAME = "gemini-2.5-flash"
JUDGE_MODEL_NAME = "gemini-2.5-pro"
JUDGE_EMBEDDING_MODEL_NAME = "models/gemini-embedding-001"
RAGAS_PASS_THRESHOLD = 0.7

_CARD_PROMPT_BODY = (
    "card_type: {card_type}\ndepth: {depth}\n"
    "keyword: {keyword}\nseverity: {severity}\nsub_category: {sub_category}\n"
    "{curator_guidance}"
    "개념 설명 참고 자료(security_guide):\n{docs_concept}\n"
    "코딩 컨벤션 참고 자료(coding_convention):\n{docs_example}\n"
    "학습 추천 참고 자료(learning_resource):\n{docs_recommend}\n"
    "코드 맥락(code_context): {code_context}\n"
    "리뷰 대상 코드:\n{code_snippet}\n\n"
    "다음 키를 가진 JSON 객체만 반환해 (마크다운 문법 사용 금지 — **bold**, # 헤더, bullet 기호 등 절대 쓰지 말 것):\n"
    "- explanation: 이 취약점이 무엇인지, e-commerce 서비스 맥락에서 왜 위험한지를 포함해 최대 한 단락으로 설명 (개발자가 쉽게 이해할 수 있게)\n"
    "- why_dangerous: e-commerce 환경에서 이 취약점이 실제로 어떤 피해를 줄 수 있는지 최대 한 단락으로 구체적으로 설명\n"
    "- core_summary: 핵심 한 줄 요약 (마크다운 없이 평문)\n"
    "- after_code: 위의 '리뷰 대상 코드'를 keyword와 sub_category 기준의 이슈를 직접 수정한 코드. 새로운 예시 코드 작성 금지. 코드펜스 기호 없이 순수 코드만. 핵심 변경사항에는 해당 코드 바로 윗줄에 별도 줄로 코멘트 추가 (인라인 코멘트 금지)\n"
    "- learning_recommendations: 학습 추천 최대 7개, 각각 title(짧은 제목)과 description(한 문장). "
    "리뷰 대상 코드의 구체적인 문제(예: 어떤 메서드/패턴을 썼는지)와 연결해서 추천해줘\n"
    '{{"explanation": string, "why_dangerous": string, "core_summary": string, "after_code": string|null, "learning_recommendations": [{{"title": string, "description": string}}]}}'
)

# D18 — templates that tell the Builder Agent to write cards of different depth (T10)
DEEP_CARD_PROMPT = (
    "아래 코드 리뷰 이슈를 바탕으로 학습 카드를 JSON으로 생성해줘.\n"
    "이 카드는 심화 학습용이다 — severity가 높거나 같은 실수를 반복한 개발자를 위한 것이다. "
    "정보량을 늘리는 게 아니라 '이번엔 확실히 이해되게' 만드는 게 목표이므로, "
    "기초 개념부터 차근차근 설명하고 비유와 구체적인 예시를 풍부하게 사용해줘.\n"
    + _CARD_PROMPT_BODY
)
QUICK_CARD_PROMPT = (
    "아래 코드 리뷰 이슈를 바탕으로 학습 카드를 JSON으로 생성해줘.\n"
    "이 카드는 빠른 확인용이다 — 핵심만 간결하게 요약해서 짧은 시간 안에 확인할 수 있도록 작성해줘.\n"
    + _CARD_PROMPT_BODY
)


def route_card_type(issue: ReviewIssue) -> str:
    """D16 — branch the card type (concept explanation / code fix) on whether code_snippet exists."""
    return "code_fix" if issue.code_snippet else "concept"


def determine_depth(issue: ReviewIssue, mistake_count: int = 0) -> str:
    """D18 — deep if severity is critical/high or the same keyword mistake occurred 3 or more times, otherwise quick."""
    return "deep" if (issue.severity in ("critical", "high") or mistake_count >= 3) else "quick"


def _parse_llm_json(text: str) -> dict:
    """Parse the Gemini response as JSON — after removing markdown code fences."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*\n?", "", text)
        text = re.sub(r"\n?\s*```$", "", text)
        text = text.strip()
    return json.loads(text)


def _format_docs(docs: list[dict] | None) -> str:
    if not docs:
        return "(검색된 참고 문서 없음 — 자체 지식 기반으로 작성)"
    lines = []
    for doc in docs:
        lines.append(f"- {doc.get('content', '')}")
        parent_content = doc.get("parent_content")
        if parent_content:
            lines.append(f"  (관련 맥락: {parent_content})")
    return "\n".join(lines)


def _format_curator_guidance(curator_instruction: dict | None) -> str:
    """Pass focus/analogy/key_points from curator_instruction (D22) to the Builder prompt as extra instructions (T14/D23, additive)."""
    if curator_instruction is None:
        return ""
    key_points = curator_instruction.get("key_points") or []
    return (
        "Curator 지시 — 이 개발자에게 맞춰 아래 초점/비유/핵심 포인트를 카드에 반영해줘:\n"
        f"focus: {curator_instruction.get('focus', '')}\n"
        f"analogy: {curator_instruction.get('analogy', '')}\n"
        f"key_points: {', '.join(key_points)}\n"
    )


@traceable(run_type="llm", name="build_card")
async def build_card(
    *,
    issue: ReviewIssue,
    docs_concept: list[dict] | None,
    docs_example: list[dict] | None,
    docs_recommend: list[dict] | None,
    depth: str,
    card_type: str,
    curator_instruction: dict | None = None,
) -> dict:
    """Builder Agent (gemini-2.5-flash) — turns RAG search results + issue information into learning card JSON.

    If curator_instruction (D22) is passed, focus/analogy/key_points are added to the prompt as extra instructions (T14/D23, additive).
    """
    template = DEEP_CARD_PROMPT if depth == "deep" else QUICK_CARD_PROMPT
    prompt = template.format(
        card_type=card_type,
        depth=depth,
        keyword=issue.keyword,
        severity=issue.severity,
        sub_category=issue.sub_category or "(없음)",
        curator_guidance=_format_curator_guidance(curator_instruction),
        docs_concept=_format_docs(docs_concept),
        docs_example=_format_docs(docs_example),
        docs_recommend=_format_docs(docs_recommend),
        code_context=issue.code_context or "(없음)",
        code_snippet=issue.code_snippet or "(code_snippet 없음)",
    )
    model = genai.GenerativeModel(BUILDER_MODEL_NAME)
    # Without response_mime_type, Gemini wraps the JSON in a markdown code fence (```json ... ```) and json.loads fails
    # Gemini occasionally returns malformed JSON, so retry up to 3 times
    last_exc: Exception = RuntimeError("build_card: no attempts made")
    for _ in range(3):
        try:
            response = await asyncio.wait_for(
                model.generate_content_async(
                    prompt,
                    generation_config=genai.GenerationConfig(response_mime_type="application/json"),
                ),
                timeout=GEMINI_TIMEOUT_SECONDS,
            )
        except TimeoutError as exc:
            raise TimeoutError(f"build_card: Gemini 응답 시간 초과 ({GEMINI_TIMEOUT_SECONDS}s)") from exc
        try:
            return _parse_llm_json(response.text)
        except json.JSONDecodeError as e:
            last_exc = e
    raise last_exc


def _skip_ragas_eval() -> bool:
    """SKIP_RAGAS_EVAL=true — our own cost-control flag that skips the RAGAS evaluation loop (spec appendix, see BACKEND_SPEC.md)."""
    return os.environ.get("SKIP_RAGAS_EVAL", "false").lower() == "true"


def _ragas_reason(faithfulness_score: float, relevancy_score: float) -> str | None:
    """Classify why the evaluation failed, to choose the D26 retry hint (curator_agent._retry_hint) (T12/D14).

    Low faithfulness takes priority over low relevancy — a card not grounded in the documents
    needs its evidence narrowed with narrow_query before asking whether it is relevant to the question.
    """
    if faithfulness_score < RAGAS_PASS_THRESHOLD:
        return "low_faithfulness"
    if relevancy_score < RAGAS_PASS_THRESHOLD:
        return "low_relevancy"
    return None


# D26 — mapping of ragas_reason → curator_agent hint (T13). Reasons not in the mapping (None etc.) use hint=None.
_RETRY_HINT_BY_REASON = {
    "low_faithfulness": "narrow_query",
    "low_relevancy": "change_framing",
}


@traceable(run_type="chain", name="ragas_eval")
async def ragas_eval(card: dict, docs: list[dict]) -> dict:
    """Validator Agent (gemini-2.5-pro + RAGAS) — decides whether faithfulness/answer_relevancy ≥ 0.7 passes (Section 6).

    Uses the card's core claims (explanation+core_summary) as the answer, rather than question=keyword,
    and all retrieved documents as contexts, to measure whether the card is faithful to its sources.
    reason is None on pass, "low_faithfulness"|"low_relevancy" on failure (T12/D14, see _ragas_reason).
    """
    from ragas import SingleTurnSample
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics import answer_relevancy, faithfulness
    from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings

    judge_llm = LangchainLLMWrapper(ChatGoogleGenerativeAI(model=JUDGE_MODEL_NAME))
    faithfulness.llm = judge_llm
    answer_relevancy.llm = judge_llm
    # answer_relevancy computes cosine similarity between generated questions and the original, so it needs an embedding model separate from the judge LLM.
    # The native ragas GoogleEmbeddings only provides embed_text, so it is incompatible with answer_relevancy, which uses the older interface (embed_query)
    answer_relevancy.embeddings = LangchainEmbeddingsWrapper(
        GoogleGenerativeAIEmbeddings(model=JUDGE_EMBEDDING_MODEL_NAME)
    )
    retrieved_contexts: list[str] = []
    for doc in docs:
        retrieved_contexts.append(doc.get("content", ""))
        parent_content = doc.get("parent_content")
        if parent_content:
            retrieved_contexts.append(parent_content)

    sample = SingleTurnSample(
        user_input=card.get("explanation", ""),
        response=f"{card.get('explanation', '')}\n{card.get('core_summary', '')}",
        retrieved_contexts=retrieved_contexts,
    )
    try:
        faithfulness_score, relevancy_score = await asyncio.wait_for(
            asyncio.gather(
                faithfulness.single_turn_ascore(sample),
                answer_relevancy.single_turn_ascore(sample),
            ),
            timeout=GEMINI_TIMEOUT_SECONDS,
        )
    except TimeoutError as exc:
        raise TimeoutError(f"ragas_eval: RAGAS judge LLM 응답 시간 초과 ({GEMINI_TIMEOUT_SECONDS}s)") from exc
    passed = faithfulness_score >= RAGAS_PASS_THRESHOLD and relevancy_score >= RAGAS_PASS_THRESHOLD
    return {"passed": passed, "reason": _ragas_reason(faithfulness_score, relevancy_score)}


async def fallback_card(
    *,
    issue: ReviewIssue,
    depth: str,
    card_type: str,
    curator_instruction: dict | None = None,
) -> dict:
    """After 3 failed RAGAS evaluations — generate the card from the LLM's own knowledge without RAG context (D30, the "LLM-generated" fallback)."""
    return await build_card(
        issue=issue,
        docs_concept=None,
        docs_example=None,
        docs_recommend=None,
        depth=depth,
        card_type=card_type,
        curator_instruction=curator_instruction,
    )


@traceable(run_type="retriever", name="embed_query_fields")
async def _embed_query_fields(query_fields: dict[str, str]) -> tuple[list[float], list[float], list[float]]:
    """Embed the 3 query_fields (보안/코딩컨벤션/코드성능검증) concurrently — latency becomes the maximum rather than the sum."""
    return await asyncio.gather(
        embed_query(query_fields["보안"]),
        embed_query(query_fields["코딩컨벤션"]),
        embed_query(query_fields["코드성능검증"]),
    )


def _concept_search_params(
    issue: ReviewIssue,
    query_fields: dict[str, str],
    embedding1: list[float],
    embedding3: list[float],
) -> tuple[list[float], str]:
    """D37 — if query_fields["보안"] equals the D15 fallback (build_search1_text), Gemini judged this
    issue unrelated to security and left it empty, so the "concept explanation" reference (docs_concept)
    is searched in the "코드성능검증" category."""
    if query_fields["보안"] == build_search1_text(issue):
        return embedding3, "코드성능검증"
    return embedding1, "보안"


def _recommend_search_params(
    query_fields: dict[str, str],
    embedding1: list[float],
    embedding3: list[float],
) -> tuple[list[float], str]:
    """D37 — if query_fields["코드성능검증"] is empty (no fallback), Gemini judged this issue
    unrelated to performance, so the "learning recommendation" reference (docs_recommend) is searched
    in the "보안" category."""
    if not query_fields["코드성능검증"]:
        return embedding1, "보안"
    return embedding3, "코드성능검증"


@traceable(name="generate_card")
async def generate_card(
    issue: ReviewIssue,
    adapter: SearchAdapter,
    mistake_count: int = 0,
    profile: DeveloperProfile | None = None,
    config: dict | None = None,
) -> CurriculumPlan:
    """Takes 1 issue, runs the 3 RAG searches → builds the card → creates the curriculum_plan record.

    Propagates config["metadata"]["trace_id"] (injected by AgentHarness.run()) through tracing_context so that
    the LangSmith runs of the curator_agent/rag_search/build_card/ragas_eval calls inside
    share one trace_id and the whole card generation can be viewed as a single group.
    """
    meta = (config or {}).get("metadata") or {}
    with tracing_context(metadata=meta):
        return await _generate_card_impl(issue, adapter, mistake_count, profile)


async def _generate_card_impl(
    issue: ReviewIssue,
    adapter: SearchAdapter,
    mistake_count: int = 0,
    profile: DeveloperProfile | None = None,
) -> CurriculumPlan:
    """Takes 1 issue, runs the 3 RAG searches → builds the card → creates the curriculum_plan record.

    The RAG search text comes from curator_instruction.query_fields (보안/코딩컨벤션/코드성능검증), chosen by
    the Curator Agent, instead of the fixed D15 rules (build_search1/2/3_text) (T13/D22).
    External API errors such as embed_query timeouts are recorded as status='failed' + error_message (T6).
    """
    if profile is None:
        profile = {"weak_categories": [], "past_mistakes": []}

    curator_instruction = await curator_agent(profile=profile, issue=issue)
    query_fields = curator_instruction["query_fields"]

    try:
        embedding1, embedding2, embedding3 = await _embed_query_fields(query_fields)
    except httpx.TimeoutException as exc:
        return CurriculumPlan(
            issue_id=issue.id,
            status="failed",
            llm_fallback=False,
            error_message=f"embed_query timeout: {exc}",
            card_content=None,
            curator_instruction=curator_instruction,
            attempt_count=0,
        )

    concept_embedding, concept_category = _concept_search_params(issue, query_fields, embedding1, embedding3)
    recommend_embedding, recommend_category = _recommend_search_params(query_fields, embedding1, embedding3)
    docs_concept = await rag_search(adapter, concept_embedding, category=concept_category)
    docs_example = await rag_search(adapter, embedding2, category="코딩컨벤션")
    docs_recommend = await rag_search(adapter, recommend_embedding, category=recommend_category)

    llm_fallback = docs_concept is None or docs_example is None
    depth = determine_depth(issue, mistake_count=mistake_count)
    card_type = route_card_type(issue)

    ragas_reason: str | None = None
    attempt_count = 0
    try:
        if llm_fallback or _skip_ragas_eval():
            # If llm_fallback=True there are no docs to measure faithfulness against (D30) → skip RAGAS
            # If SKIP_RAGAS_EVAL=true, skip the evaluation loop entirely to save cost (our own cost-control flag)
            attempt_count = 1
            card_content = await build_card(
                issue=issue,
                docs_concept=docs_concept,
                docs_example=docs_example,
                docs_recommend=docs_recommend,
                depth=depth,
                card_type=card_type,
                curator_instruction=curator_instruction,
            )
        else:
            # Combine the 3 docs and pass them as RAGAS contexts (Section 6)
            all_docs = [*(docs_concept or []), *(docs_example or []), *(docs_recommend or [])]
            for attempt in range(3):
                attempt_count = attempt + 1
                card_content = await build_card(
                    issue=issue,
                    docs_concept=docs_concept,
                    docs_example=docs_example,
                    docs_recommend=docs_recommend,
                    depth=depth,
                    card_type=card_type,
                    curator_instruction=curator_instruction,
                )
                try:
                    result = await ragas_eval(card_content, all_docs)
                except TimeoutError:
                    # RAGAS judge LLM timed out — a retry would wait for the same judge call again and
                    # likely time out again, so unlike low_faithfulness/low_relevancy, stop the loop
                    # immediately without retrying. card_content was already built by build_card() from
                    # RAG documents (llm_fallback stays False), so only RAGAS validation is skipped and it is used as-is —
                    # replacing it with fallback_card() (no RAG) would break the RAG-based
                    # consistency of learning_recommendations.
                    ragas_reason = "ragas_timeout"
                    break
                ragas_reason = result["reason"]
                if result["passed"]:
                    break
                if attempt < 2:
                    # D26 — call curator_agent again with the hint matching the failure reason (ragas_reason)
                    # to choose new query_fields and repeat the RAG search.
                    hint = _RETRY_HINT_BY_REASON.get(ragas_reason)
                    curator_instruction = await curator_agent(profile=profile, issue=issue, hint=hint)
                    query_fields = curator_instruction["query_fields"]
                    embedding1, embedding2, embedding3 = await _embed_query_fields(query_fields)
                    concept_embedding, concept_category = _concept_search_params(issue, query_fields, embedding1, embedding3)
                    recommend_embedding, recommend_category = _recommend_search_params(query_fields, embedding1, embedding3)
                    docs_concept = await rag_search(adapter, concept_embedding, category=concept_category)
                    docs_example = await rag_search(adapter, embedding2, category="코딩컨벤션")
                    docs_recommend = await rag_search(adapter, recommend_embedding, category=recommend_category)
                    all_docs = [*(docs_concept or []), *(docs_example or []), *(docs_recommend or [])]
            else:
                # All 3 attempts failed → replace with fallback_card(), llm_fallback=True (T3)
                card_content = await fallback_card(
                    issue=issue,
                    depth=depth,
                    card_type=card_type,
                    curator_instruction=curator_instruction,
                )
                llm_fallback = True
    except Exception as exc:
        # build_card()/fallback_card() — Gemini API errors, JSON parse failures etc. (T6).
        # fallback_card() is the last safety net after 3 RAGAS failures; if it also fails there is no alternative left → record status='failed'
        return CurriculumPlan(
            issue_id=issue.id,
            status="failed",
            llm_fallback=False,
            error_message=str(exc),
            card_content=None,
            curator_instruction=curator_instruction,
            attempt_count=attempt_count,
        )

    # before_code: null without code_snippet (the frontend renders a single column)
    card_content["before_code"] = issue.code_snippet or None
    # Remove the markdown code fence if after_code contains one
    if card_content.get("after_code"):
        card_content["after_code"] = re.sub(r"^```[\w]*\n?", "", card_content["after_code"]).rstrip("`").strip()
    # header: built directly from the issue metadata (no LLM generation needed)
    card_content["header"] = {
        "keyword": issue.keyword,
        "name_of_function": issue.name_of_function or "",
        "language": issue.programming_language or "",
        "framework": issue.framework or "",
        "framework_version": issue.framework_version or "",
    }

    return CurriculumPlan(
        issue_id=issue.id,
        status="completed",
        llm_fallback=llm_fallback,
        error_message=None,
        card_content=card_content,
        ragas_reason=ragas_reason,
        curator_instruction=curator_instruction,
        attempt_count=attempt_count,
    )
