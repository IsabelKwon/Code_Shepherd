"""LLM-judge layer — the LLM re-judges severity/suggestion of the issues found by the tools.

Mirrors the dev2/nodes/llm_judge.py blueprint as a self-contained version for the app/ contract (IssueItem).
Injects context (architecture_docs / coding_conventions / previous_pr_issues) into the prompt
to strengthen the basis for the judgment.

Design invariants:
  - **mock = harmless no-op**: with USE_MOCK_LLM=true (the current production default) the original issues
    are returned unchanged. app/ is a live stub, so it does not pollute the output with mock
    placeholders. Real re-judging happens only with USE_MOCK_LLM=false.
  - **graceful**: keeps the original severity/suggestion on a timeout, parsing failure or per-issue exception
    (CLAUDE.md §6·§12). An LLM failure does not stop the analysis.
  - **lazy import**: langchain_anthropic is imported only in the real call path
    (so that loading the module does not break in mock environments or when it is not installed).

Model routing (cost optimization):
  Critical → claude-sonnet-4-6   (direct impact on security/quality)
  Major    → claude-haiku-4-5    (fast and cheap)
  Minor    → LLM skipped          (trust the CLI tool's judgment)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re

from shared.contracts import AnalysisContext, DeveloperProfile, IssueItem, IssueSummary

log = logging.getLogger(__name__)

MODEL_ROUTING: dict[str, str | None] = {
    "Critical": "claude-sonnet-4-6",
    "Major": "claude-haiku-4-5-20251001",
    "Minor": None,  # LLM skipped — trust the CLI tool's judgment
}

VALID_SEVERITIES = frozenset({"Critical", "Major", "Minor"})
LLM_TIMEOUT_SEC = 30.0

# Cache of ChatAnthropic instances per model
_llm_cache: dict[str, object] = {}


def _use_mock() -> bool:
    return os.getenv("USE_MOCK_LLM", "true").lower() == "true"


def summarize(issues: list[IssueItem]) -> IssueSummary:
    """Recalculates the severity summary from issues after re-judging."""
    summary = IssueSummary()
    for issue in issues:
        if issue.severity == "Critical":
            summary.critical += 1
        elif issue.severity == "Major":
            summary.major += 1
        else:
            summary.minor += 1
    return summary


# ── prompt builder ─────────────────────────────────────────────────────────

def build_judge_prompt(
    issue: IssueItem,
    context: AnalysisContext,
    developer_level: str,
    tech_stack: list[str],
) -> str:
    """Builds the severity re-judging prompt with the 3 context fields injected.

    - coding_conventions  → more weight for convention violations
    - previous_pr_issues  → raise/emphasize severity for repeated mistakes
    - architecture_docs   → evidence from the architecture context
    """
    parts: list[str] = []
    if context.coding_conventions:
        parts.append(f"[사내 코딩 컨벤션]\n{context.coding_conventions}")
    if context.previous_pr_issues:
        joined = "\n".join(f"- {p}" for p in context.previous_pr_issues)
        parts.append(
            "[이 개발자의 과거 반복 이슈]\n"
            f"{joined}\n"
            "위 패턴과 일치하면 반복 실수이므로 severity를 상향하거나 강조하라."
        )
    if context.architecture_docs:
        docs = "\n---\n".join(context.architecture_docs[:3])
        parts.append(f"[관련 아키텍처/지식 문서]\n{docs}")

    context_block = "\n\n".join(parts) if parts else "(추가 context 없음)"
    stack = ", ".join(tech_stack) if tech_stack else "미상"

    return (
        "당신은 시니어 코드 리뷰어다. 정적/보안 도구가 발견한 이슈 1건의 severity를 "
        "주어진 사내 context를 근거로 재판단한다.\n\n"
        f"개발자 숙련도: {developer_level} / 기술 스택: {stack}\n\n"
        f"{context_block}\n\n"
        "[도구가 발견한 이슈]\n"
        f"- 파일: {issue.file}\n"
        f"- 라인: {issue.line}\n"
        f"- 규칙: {issue.rule_id}\n"
        f"- 현재 severity: {issue.severity}\n"
        f"- 메시지: {issue.message}\n\n"
        "다음 JSON만 출력하라(코드펜스/설명 금지):\n"
        '{"severity": "Critical|Major|Minor", "suggestion": "구체적 교정 방향", '
        '"rationale": "판단 근거 한 줄"}'
    )


# ── LLM response parsing ───────────────────────────────────────────────────

def _extract_json_object(content: object) -> str:
    """Extracts the JSON body for json.loads from the LLM response (removes code fences/extra text)."""
    if isinstance(content, list):
        text = "".join(
            b.get("text", "") if isinstance(b, dict) else str(b) for b in content
        )
    else:
        text = content if isinstance(content, str) else str(content)

    s = text.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z0-9_-]*[ \t]*\r?\n?", "", s)
        s = re.sub(r"\r?\n?```[ \t]*$", "", s).strip()
    if not s.startswith("{"):
        start = s.find("{")
        end = s.rfind("}")
        if start != -1 and end > start:
            s = s[start : end + 1]
    return s.strip()


def _get_llm(model_id: str):
    """ChatAnthropic instance (cached). langchain_anthropic is lazily imported only here."""
    if model_id not in _llm_cache:
        from langchain_anthropic import ChatAnthropic  # lazy — only in the real call path

        _llm_cache[model_id] = ChatAnthropic(
            model=model_id,
            temperature=0,  # Severity classification needs deterministic output
            api_key=os.getenv("ANTHROPIC_API_KEY"),
        )
    return _llm_cache[model_id]


async def _call_llm_with_retry(prompt: str, model_id: str, max_retries: int = 1) -> dict:
    """LLM call + JSON parsing + retries (CLAUDE.md §12). Returns {} if everything fails."""
    from langchain_core.messages import HumanMessage  # lazy

    llm = _get_llm(model_id)
    for attempt in range(max_retries + 1):
        raw_text: str | None = None
        try:
            response = await llm.ainvoke([HumanMessage(content=prompt)])
            raw_text = _extract_json_object(response.content)
            parsed = json.loads(raw_text)
            if parsed.get("severity") not in VALID_SEVERITIES:
                log.warning(
                    "llm_judge: invalid severity '%s' (%d/%d) — retry",
                    parsed.get("severity"), attempt + 1, max_retries + 1,
                )
                continue
            return parsed
        except json.JSONDecodeError as exc:
            log.warning(
                "llm_judge: JSON parse fail (%d/%d) — %s | raw=%.100s",
                attempt + 1, max_retries + 1, exc,
                raw_text if raw_text is not None else "(no response)",
            )
    log.error("llm_judge: all %d attempts failed — fallback", max_retries + 1)
    return {}


async def _judge_single_issue(
    issue: IssueItem,
    context: AnalysisContext,
    developer_level: str,
    tech_stack: list[str],
) -> IssueItem:
    """Re-judges a single issue. Minor is skipped; the original is kept on failure/timeout."""
    model_id = MODEL_ROUTING.get(issue.severity)
    if model_id is None:  # Minor — LLM skipped
        return issue

    prompt = build_judge_prompt(issue, context, developer_level, tech_stack)
    try:
        llm_result = await asyncio.wait_for(
            _call_llm_with_retry(prompt, model_id), timeout=LLM_TIMEOUT_SEC
        )
    except asyncio.TimeoutError:
        log.warning("llm_judge: %s timed out — keeping the original", issue.severity)
        llm_result = {}

    if not llm_result:  # Parsing failure or timeout → keep the original
        return issue

    new_severity = llm_result.get("severity", issue.severity)
    new_suggestion = llm_result.get("suggestion", issue.suggestion)
    return issue.model_copy(update={"severity": new_severity, "suggestion": new_suggestion})


async def judge_issues(
    issues: list[IssueItem],
    context: AnalysisContext,
    developer: DeveloperProfile | None,
) -> list[IssueItem]:
    """Applies LLM severity re-judging to the issue list.

    With USE_MOCK_LLM=true (default) returns the originals unchanged (no-op). The real LLM runs only when false.
    A per-issue exception falls back to the original (CLAUDE.md §12) — never stops the whole run.
    """
    if not issues or _use_mock():
        return issues

    developer_level = developer.skill_level if developer else "junior"
    tech_stack = developer.tech_stack if developer else []

    tasks = [
        _judge_single_issue(issue, context, developer_level, tech_stack)
        for issue in issues
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    judged: list[IssueItem] = []
    for idx, result in enumerate(results):
        if isinstance(result, Exception):
            log.error("llm_judge: issue %d exception — %s | keeping the original", idx, result)
            judged.append(issues[idx])
        else:
            judged.append(result)
    return judged
