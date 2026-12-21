"""Generates PR comment markdown — LLM mode or heuristic fallback.

Calls the LLM if one of the API keys (OPENAI / ANTHROPIC / GOOGLE) is set;
otherwise combines message + suggestion directly in a markdown template.
The caller does not need to care which mode is used — it always returns a markdown string with the same structure.
"""
from __future__ import annotations

import os

from contracts import CombinedIssue

# severity → emoji mapping
_SEVERITY_EMOJI: dict[str, str] = {
    "Critical": "🔴",
    "Major": "🟡",
    "Minor": "🔵",
}

# skill_level → LLM prompt tone hint
_TONE_HINTS: dict[str, str] = {
    "junior": "자세한 설명, 예시 코드, 왜 문제인지, 다음 단계를 포함하세요.",
    "mid": "핵심과 개선안을 간결하게 설명하세요.",
    "senior": "한 줄 요약으로 핵심만 전달하세요.",
}


# ── public functions ──────────────────────────────────────────────────────────

def refine(
    issues: list[CombinedIssue],
    verdict: str,
    skill_level: str = "mid",
) -> str:
    """Issue list → returns the PR comment markdown string.

    Args:
        issues: list of aggregated CombinedIssues.
        verdict: "lgtm" | "rework" | "escalate"
        skill_level: "junior" | "mid" | "senior" (affects the tone only in LLM mode)

    Returns:
        Markdown string to use as the GitHub PR comment body.
    """
    if not issues:
        return "## 🤖 자동 리뷰\n\n리뷰 통과 ✅"

    if _has_api_key():
        prompt = _build_prompt(issues, verdict, skill_level)
        return _call_llm(prompt)

    return _heuristic_refine(issues, verdict)


# ── internal functions (can be patched in tests) ──────────────────────────────

def _has_api_key() -> bool:
    """True if GOOGLE_API_KEY (Gemini) is set."""
    return bool(os.getenv("GOOGLE_API_KEY"))


def _build_header(verdict: str, issues: list[CombinedIssue]) -> str:
    major = sum(1 for i in issues if i.severity == "Major")
    minor = sum(1 for i in issues if i.severity == "Minor")
    return f"## 🤖 자동 리뷰 ({verdict} · Major {major} · Minor {minor})"


def _heuristic_refine(issues: list[CombinedIssue], verdict: str) -> str:
    """Without an API key — combines message + suggestion into a markdown structure."""
    lines: list[str] = [_build_header(verdict, issues), ""]

    for issue in issues:
        emoji = _SEVERITY_EMOJI.get(issue.severity, "•")
        line_info = f"{issue.file}:{issue.line}" if issue.line is not None else issue.file
        lines.append(f"### {emoji} {issue.severity}: {issue.rule_id} ({line_info})")
        lines.append(issue.message)
        lines.append("")
        if issue.suggestion:
            lines.append(f"💡 {issue.suggestion}")
        lines.append("")

    return "\n".join(lines).rstrip()


def _build_prompt(
    issues: list[CombinedIssue],
    verdict: str,
    skill_level: str,
) -> str:
    """Builds the prompt to send to the LLM."""
    tone = _TONE_HINTS.get(skill_level, _TONE_HINTS["mid"])
    header = _build_header(verdict, issues)

    issues_text = "\n".join(_issue_to_line(i) for i in issues)

    # RAG §5ⓑ: add the citation instruction if at least one in-house guide was retrieved.
    guide_instruction = (
        "\n\n사내 가이드(📖)가 제공된 이슈는 그 내용을 근거로 인용하고,"
        " 출처 링크가 있으면 코멘트에 포함하세요."
        if any(i.rag_context for i in issues)
        else ""
    )

    template_example = (
        "### {emoji} {severity}: {rule_id} ({file}:{line})\n"
        "{message}\n\n"
        "💡 {suggestion}"
    )

    return (
        f"당신은 코드 리뷰 봇입니다. 대상 개발자 수준: {skill_level}.\n"
        f"톤 지침: {tone}{guide_instruction}\n\n"
        f"verdict: {verdict}\n"
        f"이슈 목록:\n{issues_text}\n\n"
        f"아래 마크다운 형식으로 PR 코멘트를 작성하세요:\n\n"
        f"{header}\n\n"
        f"{template_example}"
    )


def _issue_to_line(i: CombinedIssue) -> str:
    """One issue as a prompt line. Appends the in-house guide if there is a rag_context (RAG §5ⓑ)."""
    line = f"- [{i.severity}] {i.rule_id} ({i.file}:{i.line}): {i.message}. 제안: {i.suggestion}"
    if i.rag_context:
        line += f"\n  📖 사내 가이드:\n  {i.rag_context}"
    return line


def _call_llm(prompt: str) -> str:
    """Calls the real LLM API (Gemini 2.5 Flash) — mocked in tests."""
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        return ""

    import google.generativeai as genai  # type: ignore

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(os.getenv("LLM_MODEL", "gemini-2.5-flash"))
    response = model.generate_content(prompt)
    return response.text
