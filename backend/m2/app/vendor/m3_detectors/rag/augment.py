"""Search results → rag_context format for comments (qualitative guides only, RAG design doc §5ⓑ·§6).

Middleware role: searches the in-house guide with the message of each detected issue and fills issue.rag_context.
The output contract (AgentOutput) does not change — only the optional Issue field rag_context is filled.
Never takes part in quantitative verdicts (coverage % etc.).
"""
from __future__ import annotations

from contracts import Issue
from rag.retriever import search_convention


def format_context(docs: list[dict]) -> str:
    """Formats retrieved document pieces as a string to quote in comments. Empty string if there are none."""
    if not docs:
        return ""
    blocks: list[str] = []
    for d in docs:
        title = d.get("doc_title") or "사내 가이드"
        url = d.get("source_url") or ""
        content = (d.get("content") or "").strip()
        head = f"📖 [{title}]({url})" if url else f"📖 {title}"
        blocks.append(f"{head}\n{content}" if content else head)
    return "\n\n".join(blocks)


def augment_issues(issues: list[Issue], search=search_convention) -> None:
    """Searches the in-house guide with each issue's message and fills issue.rag_context (modified in place).

    search can be injected (for tests). Search failure/no results → rag_context stays an empty string.
    """
    for issue in issues:
        docs = search(issue.message)  # Risk 4: the whole message
        issue.rag_context = format_context(docs)
