"""
Stage 5b: metadata validation Agent (trc_0005b)

Uses Gemini once more to check that the metadata extracted by Gemini in Stage 5
actually matches the document content.

Checks:
    1. Whether title is "제목 없음" or empty (fallback detection)
    2. Whether category is a valid value
    3. Gemini scores how well the metadata matches the document content from 0.0~1.0
    4. Adds to the HITL queue when score < METADATA_QUALITY_THRESHOLD or a fallback is detected

Output:
    state["metadata_valid"]         True/False
    state["metadata_score"]         0.0~1.0
    state["metadata_issues"]        list of problems found
    state["hitl_required"]          if True, the pipeline pauses
"""

from __future__ import annotations

import json
import logging
import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.pipeline.models import DocPipelineState

logger = logging.getLogger(__name__)

from langchain_core.messages import HumanMessage, SystemMessage

from app.pipeline._gemini import call_gemini_with_retry, parse_gemini_json

METADATA_QUALITY_THRESHOLD = float(os.getenv("METADATA_QUALITY_THRESHOLD", "0.7"))

import app.pipeline._category_definitions as _cat_defs
from app.pipeline._category_definitions import build_category_prompt_snippet

FALLBACK_TITLE = "제목 없음"

# New technology domain keywords — detect domains not in the existing VALID_CATEGORIES.
# Even if Stage 5 picks an existing category, these keywords trigger KB Evolution HITL.
_EMERGING_DOMAIN_KEYWORDS: list[str] = [
    # Quantum technology
    "양자컴퓨팅", "양자 컴퓨팅", "양자컴퓨터", "양자 컴퓨터",
    "Post-Quantum", "PQC", "QKD", "양자 키 분배", "양자 내성",
    "CRYSTALS-Kyber", "CRYSTALS-Dilithium",
    # Distributed ledger / Web3
    "블록체인", "Web3", "NFT", "스마트 컨트랙트", "탈중앙화",
    "DeFi", "DAO", "크립토",
    # Neural interfaces
    "뇌-컴퓨터 인터페이스", "BCI", "뇌컴퓨터",
    # Other emerging technology domains
    "메타버스", "홀로그램 컴퓨팅", "광자 컴퓨팅",
]


def detect_emerging_domain_keywords(
    title: str,
    tags: list[str],
    markdown: str,
) -> bool:
    """
    Return True if a new technology domain keyword is in the title, tags or body.

    Even if Stage 5 decided category_is_new=False, when this function returns True
    Stage 5b must trigger KB Evolution HITL.
    """
    corpus = " ".join([title] + tags + [markdown[:1000]])
    corpus_lower = corpus.lower()
    for keyword in _EMERGING_DOMAIN_KEYWORDS:
        if keyword.lower() in corpus_lower:
            return True
    return False

_SYSTEM_PROMPT = f"""\
당신은 사내 문서 메타데이터 검증 에이전트입니다.
Stage 5에서 추출된 메타데이터가 실제 문서 내용을 정확히 대표하는지 독립적으로 검증하는 것이 유일한 임무입니다.

출력 형식 규칙 (절대 준수):
- 응답은 반드시 순수 JSON 객체여야 합니다.
- 코드 블록(```), 설명 텍스트, 마크다운 형식을 일절 포함하지 않습니다.
- score: 0.0~1.0 범위의 부동소수점 (전반적인 메타데이터 정확도)
- category_correct, title_representative: 반드시 boolean (true/false)
- issues: 확인된 불일치만 포함하는 문자열 배열 (문제 없으면 [])

{build_category_prompt_snippet()}

검증 원칙:
- 메타데이터만 보고 판단하지 않습니다. 반드시 제공된 문서 내용과 비교합니다.
- 카테고리와 제목의 적합성을 독립적으로 판단합니다.
- issues 항목은 수정 가능한 구체적 불일치를 한국어로 기술합니다.
- 애매한 경우 엄격하게 판단합니다 (score 낮추고 issues에 기록).\
"""

_VALIDATE_PROMPT = """\
아래 메타데이터가 문서 내용을 정확하게 반영하는지 검증해주세요.

다음 JSON 형식으로만 응답하세요 (다른 텍스트 포함 금지):
{{
  "score": 0.0~1.0,
  "category_correct": true/false,
  "title_representative": true/false,
  "issues": ["발견된 문제점 1", "발견된 문제점 2"]
}}

평가 기준:
- score: 전반적인 메타데이터 정확도 (0.0=완전 틀림, 1.0=완벽)
- category_correct: 카테고리가 문서 내용에 적합한가
- title_representative: 제목이 문서 내용을 대표하는가

--- 추출된 메타데이터 ---
제목: {title}
카테고리: {category}
태그: {tags}
엔티티 수: {entity_count}개

--- 문서 내용 (앞 2000자) ---
{markdown}
"""


async def stage5b_metadata_validate(state: "DocPipelineState") -> dict:
    """LangGraph node: metadata quality validation."""

    doc_id   = state["doc_id"]
    metadata = state.get("metadata") or {}
    markdown = state.get("validated_markdown") or ""
    entities = state.get("neo4j_entities") or []

    title    = metadata.get("title", "")
    category = metadata.get("category", "기타")
    tags     = metadata.get("tags", [])

    # KB Evolution fields passed from Stage5
    category_is_new   = state.get("category_is_new", False)
    category_reasoning = state.get("category_reasoning", "")
    category_alternatives = state.get("category_alternatives", [])

    # ── 1. KB Evolution branch ───────────────────────────────────────
    # (a) Stage 5 explicitly set the new category flag
    # (b) Stage 5 picked an existing category, but a new domain keyword was detected
    if category_is_new:
        logger.warning(
            "Stage 5b: new category detected — sent to KB Evolution HITL",
            extra={"doc_id": doc_id, "category": category},
        )
        issues = [
            f"새 카테고리 제안: '{category}'",
            f"AI 추론 근거: {category_reasoning}" if category_reasoning else "근거 없음",
        ]
        return {
            "metadata_valid":       False,
            "metadata_score":       0.0,
            "metadata_issues":      issues,
            "hitl_required":        True,
            "status":               "hitl_pending",
            "current_stage":        "stage5b_metadata_validate",
            "category_reasoning":   category_reasoning,
            "category_alternatives": category_alternatives,
        }

    # (c) Gemini uncertainty signal: alternative categories ≥ 2 (Phase 2)
    # Gemini's uncertainty signal also catches new domains missing from the keyword list
    if len(category_alternatives) >= 2:
        issues = [
            f"Gemini 불확실성 신호: 대안 카테고리 {len(category_alternatives)}개 제시",
            f"선택 카테고리: '{category}', 대안: {', '.join(category_alternatives[:3])}",
            f"AI 추론 근거: {category_reasoning}" if category_reasoning else "근거 없음",
        ]
        logger.warning(
            "Stage 5b: Gemini gave >= 2 alternative categories — sent to HITL for uncertainty",
            extra={"doc_id": doc_id, "alternatives": category_alternatives, "category": category},
        )
        return {
            "metadata_valid":        False,
            "metadata_score":        0.0,
            "metadata_issues":       issues,
            "hitl_required":         True,
            "status":                "hitl_pending",
            "current_stage":         "stage5b_metadata_validate",
            "category_reasoning":    category_reasoning,
            "category_alternatives": category_alternatives,
        }

    # (b) New domain keyword detected — even if Stage 5 picked an existing category
    if detect_emerging_domain_keywords(title=title, tags=tags, markdown=markdown):
        detected = [kw for kw in _EMERGING_DOMAIN_KEYWORDS
                    if kw.lower() in (" ".join([title] + tags + [markdown[:1000]]).lower())]
        issues = [
            f"신규 기술 도메인 키워드 감지: {', '.join(detected[:3])}",
            f"현재 카테고리 '{category}'가 신규 도메인을 충분히 반영하지 못할 수 있음 — KB Evolution 검토 필요",
        ]
        logger.warning(
            "Stage 5b: new domain keyword detected — sent to KB Evolution HITL",
            extra={"doc_id": doc_id, "keywords": detected, "category": category},
        )
        return {
            "metadata_valid":        False,
            "metadata_score":        0.0,
            "metadata_issues":       issues,
            "hitl_required":         True,
            "status":                "hitl_pending",
            "current_stage":         "stage5b_metadata_validate",
            "category_reasoning":    f"신규 도메인 키워드: {', '.join(detected)}",
            "category_alternatives": [],
        }

    # ── 2. Rule-based pre-check (immediate decision without LLM) ─────
    rule_issues: list[str] = []

    if not title or title == FALLBACK_TITLE:
        rule_issues.append(f"제목이 없음 (fallback 감지: '{title}')")

    if category not in _cat_defs.VALID_CATEGORIES:
        rule_issues.append(f"유효하지 않은 카테고리: '{category}'")

    if rule_issues:
        logger.warning(
            "Stage 5b: rule check failed — sent to HITL",
            extra={"doc_id": doc_id, "issues": rule_issues},
        )
        return {
            "metadata_valid":  False,
            "metadata_score":  0.0,
            "metadata_issues": rule_issues,
            "hitl_required":   True,
            "status":          "hitl_pending",
            "current_stage":   "stage5b_metadata_validate",
        }

    # ── 2. LLM-based validation ─────────────────────────────────────
    score, issues = await _validate_with_llm(
        title=title,
        category=category,
        tags=tags,
        entity_count=len(entities),
        markdown=markdown,
        doc_id=doc_id,
    )

    hitl_required = score < METADATA_QUALITY_THRESHOLD

    if hitl_required:
        logger.warning(
            "Stage 5b: metadata below the quality bar — sent to HITL",
            extra={"doc_id": doc_id, "score": score, "issues": issues},
        )
        return {
            "metadata_valid":  False,
            "metadata_score":  score,
            "metadata_issues": issues,
            "hitl_required":   True,
            "status":          "hitl_pending",
            "current_stage":   "stage5b_metadata_validate",
        }

    logger.info(
        "Stage 5b done",
        extra={"doc_id": doc_id, "score": score},
    )
    return {
        "metadata_valid":  True,
        "metadata_score":  score,
        "metadata_issues": issues if issues else None,
        "hitl_required":   False,
        "current_stage":   "stage5b_metadata_validate",
    }


async def _validate_with_llm(
    title: str,
    category: str,
    tags: list,
    entity_count: int,
    markdown: str,
    doc_id: str,
) -> tuple[float, list[str]]:
    """Evaluate the metadata quality score with Gemini."""

    if os.getenv("USE_MOCK_LLM", "false").lower() == "true":
        return 1.0, []

    sample = markdown[:2000] if len(markdown) > 2000 else markdown

    try:
        response = await call_gemini_with_retry([
            SystemMessage(content=_SYSTEM_PROMPT),
            HumanMessage(content=_VALIDATE_PROMPT.format(
                title=title,
                category=category,
                tags=", ".join(tags) if tags else "없음",
                entity_count=entity_count,
                markdown=sample,
            ))
        ])
        data = parse_gemini_json(response.content)

    except json.JSONDecodeError as e:
        logger.error(
            "Stage 5b: JSON parsing failed",
            extra={"doc_id": doc_id, "error": str(e)},
        )
        return 0.0, ["메타데이터 검증 응답 파싱 실패 — 수동 검토 필요"]

    except Exception as e:
        logger.error(
            "Stage 5b: Gemini API call failed",
            extra={"doc_id": doc_id, "error": str(e)},
        )
        return 0.0, [f"메타데이터 검증 실패: {e}"]

    score: float = float(data.get("score", 0.0))
    issues: list[str] = data.get("issues", [])

    if not data.get("category_correct", True):
        issues.insert(0, f"카테고리 불일치 — '{category}'가 문서 내용과 맞지 않음")

    if not data.get("title_representative", True):
        issues.append(f"제목 '{title}'이 문서 내용을 대표하지 않음")

    return score, issues
