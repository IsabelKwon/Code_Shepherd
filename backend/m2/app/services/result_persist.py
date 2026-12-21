"""m2 analysis results → persistence to the `review_issue` table owned by m4.

Uses the INSERT provided by m4 (parameter binding; FKs are resolved with a github_id subquery).
review_issue, pull_requests and users are tables **owned by another module (m4)**, so:

  - **Disabled** by default (opt-in). Actually INSERTs only when `M2_PERSIST_ENABLED` is truthy.
    (A safeguard so that development/tests/CI do not touch the shared cloud DB.)
  - A failure does not stop the analysis itself (graceful — returns 0).

⚠️ The severity mapping and keyword rules must line up with the m4 statistics keys (the mappings below are provisional —
   they must be confirmed with m4 in a document at integration time).
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app import analyzer
from app.contract import AgentResult
from shared.contracts import IssueItem

# Provisional mapping: m2's 3 levels (Critical/Major/Minor) → review_issue CHECK(critical/high/medium/low).
# ⚠️ Temporary values until agreed with m4. (low is currently unused)
_SEVERITY_MAP = {
    "Critical": "critical",
    "Major": "high",
    "Minor": "medium",
}

# rule_id prefix → keyword (domain). review_issue.keyword is NOT NULL.
_KEYWORD_BY_PREFIX = {
    "SEC-": "security",
    "OWASP-": "security",
    "SA-": "static",
    "JS-": "static",
}

# rule_id → sub_category (m4 RAG category name). If unmapped, rule_id as-is.
_SUB_CATEGORY_MAP: dict[str, str] = {
    # SQL Injection (Bandit)
    "SEC-B608": "SQL injection",
    "SEC-B610": "SQL injection",
    "SEC-B611": "SQL injection",
    # SQL Injection (Semgrep)
    "OWASP-A1": "SQL injection",
}

# File extension → programming_language (nullable, filled when available)
_LANG_BY_EXT = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
}

_INSERT_SQL = text(
    """
    INSERT INTO review_issue (
        id, pull_request_id, user_id, github_id, agent,
        severity, keyword, sub_category, code_context,
        code_snippet, suggestion, programming_language,
        framework, framework_version, name_of_function
    )
    VALUES (
        :id,
        COALESCE(
            (SELECT pr.id FROM pull_requests pr
             JOIN users u ON u.user_id = pr.user_id
             WHERE u.github_id = :github_id
             AND pr.github_pr_number = :pr_number
             LIMIT 1),
            (SELECT pr.id FROM pull_requests pr
             JOIN users u ON u.user_id = pr.user_id
             WHERE u.github_id = :github_id ORDER BY pr.submitted_at DESC LIMIT 1)
        ),
        (SELECT user_id FROM users WHERE github_id = :github_id),
        :github_id, :agent, :severity, :keyword, :sub_category, :code_context,
        :code_snippet, :suggestion, :programming_language,
        :framework, :framework_version, :name_of_function
    )
    """
)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker | None = None


def is_enabled() -> bool:
    """Whether persistence is turned on and there is a DB URL."""
    flag = (os.getenv("M2_PERSIST_ENABLED") or "").strip().lower()
    return flag in ("1", "true", "yes", "on") and bool(_database_url())


def _database_url() -> str | None:
    url = os.getenv("DATABASE_URL")
    return url if url else None


def _get_factory() -> async_sessionmaker | None:
    """async session factory (lazy). None if there is no DB URL."""
    global _engine, _session_factory
    if _session_factory is not None:
        return _session_factory
    url = _database_url()
    if not url:
        return None
    _engine = create_async_engine(url, echo=False, pool_pre_ping=True)
    _session_factory = async_sessionmaker(_engine, expire_on_commit=False)
    return _session_factory


def _keyword_for(issue: IssueItem, agent: str) -> str:
    rid = issue.rule_id or ""
    for prefix, kw in _KEYWORD_BY_PREFIX.items():
        if rid.startswith(prefix):
            return kw
    # fallback — agent domain
    return "security" if agent == "security_scan" else "static"


def _language_for(issue: IssueItem) -> str | None:
    if not issue.file:
        return None
    return _LANG_BY_EXT.get(Path(issue.file).suffix.lower())


def _issue_params(
    issue: IssueItem,
    agent: str,
    github_id: str,
    code_map: dict[str, list[str]] | None = None,
    pr_number: str | None = None,
) -> dict:
    """IssueItem → INSERT bind parameters (None for columns m2 cannot produce).

    code_snippet/code_context/name_of_function/framework are extracted from the pr_diff post-image
    based on the issue line (these columns are None without a code_map).
    """
    code_map = code_map or {}
    snippet, context = analyzer.code_for_issue(code_map, issue.file, issue.line)
    framework = analyzer.framework_in(code_map, issue.file)
    return {
        "id": str(uuid.uuid4()),
        "github_id": github_id,
        "pr_number": int(pr_number) if pr_number and str(pr_number).isdigit() else None,
        "agent": agent,
        "severity": _SEVERITY_MAP.get(issue.severity, "medium"),
        "keyword": _keyword_for(issue, agent),
        "sub_category": _SUB_CATEGORY_MAP.get(issue.rule_id or "", issue.rule_id),
        "code_context": context,
        "code_snippet": snippet,
        "suggestion": issue.suggestion,
        "programming_language": _language_for(issue),
        "framework": framework,
        # If the diff includes package.json/requirements.txt/pyproject.toml, extract it from there
        "framework_version": analyzer.framework_version_in(code_map, framework),
        "name_of_function": analyzer.function_at(code_map, issue.file, issue.line),
    }


async def persist_issues(
    result: AgentResult | None,
    github_id: str | None,
    factory: async_sessionmaker | None = None,
    pr_diff: str | None = None,
    pr_id: str | None = None,
) -> int:
    """INSERTs the issues of an AgentResult into review_issue. Returns the number of inserted rows.

    0 if disabled, no github_id, no issues, or on a DB error (graceful, non-blocking).
    If `pr_diff` is given, fills code_snippet/code_context based on the issue line.
    If `factory` is injected, it is used (for tests).
    """
    if result is None or not result.issues:
        return 0
    if not github_id:
        return 0
    if factory is None:
        if not is_enabled():
            return 0
        factory = _get_factory()
    if factory is None:
        return 0

    code_map = analyzer.extract_code_map(pr_diff) if pr_diff else {}
    params = [_issue_params(i, result.agent, github_id, code_map, pr_id) for i in result.issues]
    try:
        async with factory() as session:
            for p in params:
                await session.execute(_INSERT_SQL, p)
            await session.commit()
        return len(params)
    except Exception:  # noqa: BLE001 — a DB failure must not block the analysis
        return 0
