import json
import os
import ssl
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker

# Cloud SQL (PostgreSQL) connection
# Local development: use the Cloud SQL Auth Proxy (localhost:5432)
# Cloud Run / GCE: use the unix socket path
#
# Local proxy example:
#   DATABASE_URL=postgresql+asyncpg://user:password@localhost:5432/dev2_db
#
# Cloud Run example:
#   DATABASE_URL=postgresql+asyncpg://user:password@/dev2_db?host=/cloudsql/project:region:instance
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://user:password@localhost:5432/dev2_db"
)

# [CLAUDE.md §6] Do not print DATABASE_URL, which contains credentials, to stdout.
# [CLAUDE.md §10-3] Lazy initialization pattern
# Delay create_async_engine + sessionmaker until first use so that importing db.py
# does not fail in environments without asyncpg (CI/tests).
_engine = None
_session_factory = None


def _get_engine():
    global _engine
    if _engine is None:
        # asyncpg does not support sslmode, so enable SSL through connect_args when the host is not localhost
        # Cloud SQL uses its own certificate, so set verify_mode=CERT_NONE
        is_remote = "localhost" not in DATABASE_URL and "127.0.0.1" not in DATABASE_URL
        if is_remote:
            ssl_ctx = ssl.create_default_context()
            ssl_ctx.check_hostname = False
            ssl_ctx.verify_mode = ssl.CERT_NONE
            connect_args = {"ssl": ssl_ctx}
        else:
            connect_args = {}
        _engine = create_async_engine(
            DATABASE_URL,
            pool_pre_ping=True,
            pool_recycle=60,
            pool_size=1,
            max_overflow=0,
            connect_args=connect_args,
        )
    return _engine


def _get_session_factory():
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=_get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
        )
    return _session_factory


def _safe_db_value(v, default=""):
    if v is None:
        return default
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return v


def AsyncSessionLocal():
    """
    Returns an AsyncSession context manager.

    Usage:
        async with AsyncSessionLocal() as s:
            await s.execute(...)

    Lazily initializes the asyncpg engine on the first call.
    Can be replaced in tests with patch("dev2.db.AsyncSessionLocal").
    """
    return _get_session_factory()()


async def insert_scan_execution(
    task_id: str,
    pr_id: str,
    execution_ms: int,
    developer_id: str | None = None,
    trace_id: str | None = None,
) -> int:
    """INSERTs a scan execution record into scan_executions and returns the created id."""
    async with AsyncSessionLocal() as s:
        r = await s.execute(text("""
            INSERT INTO scan_executions (task_id, pr_id, execution_ms, user_id)
            VALUES (
                :task_id, :pr_id, :execution_ms,
                (SELECT user_id FROM users WHERE github_id = :github_id LIMIT 1)
            )
            RETURNING id
        """), {
            "task_id": task_id,
            "pr_id": pr_id,
            "execution_ms": execution_ms,
            "github_id": developer_id,
        })
        await s.commit()
        return r.scalar()


async def insert_scan_issues(scan_id: int, issues: list[dict], agent: str):
    if not issues:
        return

    async with AsyncSessionLocal() as s:
        for i in issues:
            params = {
                "scan_id": scan_id,
                "agent": agent,
                "severity": i["severity"],
                "rule_id": i["rule_id"],
                "file": i.get("file", ""),
                "line": i.get("line", 0),
                "message": i["message"],
                "suggestion": i.get("suggestion", ""),
                "similar_issues": _safe_db_value(i.get("similar_issues"), "[]"),
                "issue_type": i.get("issue_type", ""),
                "resolution_example": i.get("resolution_example", ""),
                "status": i.get("status", "Open"),
                "keyword": i.get("keyword", ""),
                "sub_keyword": i.get("sub_keyword", ""),
                "metric_value": i.get("metric_value", ""),
                "sub_category": i.get("sub_category", ""),
                "concept_id": i.get("concept_id", ""),
                "mistake_type_concept_id": i.get("mistake_type_concept_id", ""),
                "confidence_score": i.get("confidence_score", 0.0),
                "code_snippet": i.get("code_snippet", ""),
                "learning_context": _safe_db_value(i.get("learning_context"), "{}"),
                "code_context": _safe_db_value(i.get("code_context"), "{}"),
                "taxonomy": _safe_db_value(i.get("taxonomy"), "{}"),
            }

            await s.execute(text("""
                INSERT INTO scan_issues
                  (scan_id, agent, severity, rule_id, file, line, message, suggestion,
                   similar_issues, issue_type, resolution_example, status,
                   keyword, sub_keyword, metric_value, sub_category,
                   concept_id, mistake_type_concept_id,
                   confidence_score, code_snippet,
                   learning_context, code_context, taxonomy)
                VALUES
                  (:scan_id, :agent, :severity, :rule_id, :file, :line, :message, :suggestion,
                   :similar_issues, :issue_type, :resolution_example, :status,
                   :keyword, :sub_keyword, :metric_value, :sub_category,
                   :concept_id, :mistake_type_concept_id,
                   :confidence_score, :code_snippet,
                   :learning_context, :code_context, :taxonomy)
            """), params)

        await s.commit()


# severity mapping: scan_issues(Critical/Major/Minor) → review_issue(critical/high/medium)
_REVIEW_SEVERITY_MAP: dict[str, str] = {
    "Critical": "critical",
    "Major":    "high",
    "Minor":    "medium",
}


async def _lookup_pull_request_id(pr_id: str) -> str | None:
    """Looks up pull_requests.id (uuid) by pull_requests.github_pr_number.
    Returns None if not found (review_issue.pull_request_id is nullable).
    """
    try:
        pr_number = int(pr_id)
    except (ValueError, TypeError):
        return None
    async with AsyncSessionLocal() as s:
        r = await s.execute(
            text("SELECT id FROM pull_requests WHERE github_pr_number = :n LIMIT 1"),
            {"n": pr_number},
        )
        row = r.scalar()
        return str(row) if row else None


async def insert_review_issues(
    issues: list[dict],
    agent: str,
    pr_id: str,
    user_id: str | None,
    tech_stack: list[str],
) -> None:
    """INSERTs one row per issue into the review_issue table.

    Unlike scan_issues, it uses the pull_request_id (uuid), programming_language, framework and
    name_of_function columns, and severity follows the critical/high/medium scale.

    Args:
        issues:     list of enriched issues
        agent:      'static_analysis' | 'security_scan'
        pr_id:      GitHub PR number (used to look up pull_requests)
        user_id:    developer UUID
        tech_stack: the developer's tech stack (e.g. ["python", "fastapi"])
    """
    if not issues:
        return

    pull_request_id = await _lookup_pull_request_id(pr_id)
    programming_language = tech_stack[0] if tech_stack else ""
    framework = tech_stack[1] if len(tech_stack) > 1 else ""

    async with AsyncSessionLocal() as s:
        for i in issues:
            severity_raw = i.get("severity", "Minor")
            severity = _REVIEW_SEVERITY_MAP.get(severity_raw, "medium")
            await s.execute(text("""
                INSERT INTO review_issue
                  (pull_request_id, user_id, github_id, agent, severity,
                   keyword, sub_category, code_context, code_snippet,
                   suggestion, programming_language, framework,
                   name_of_function)
                VALUES
                  (:pull_request_id, :user_id, :github_id, :agent, :severity,
                   :keyword, :sub_category, :code_context, :code_snippet,
                   :suggestion, :programming_language, :framework,
                   :name_of_function)
            """), {
                "pull_request_id":      pull_request_id,
                "user_id":              user_id,
                "github_id":            pr_id,
                "agent":                agent,
                "severity":             severity,
                "keyword":              i.get("keyword") or i.get("rule_id", ""),
                "sub_category":         i.get("sub_category", ""),
                "code_context":         _safe_db_value(i.get("code_context"), ""),
                "code_snippet":         i.get("code_snippet", ""),
                "suggestion":           i.get("suggestion", ""),
                "programming_language": programming_language,
                "framework":            framework,
                "name_of_function":     i.get("name_of_function", ""),
            })
        await s.commit()


async def insert_aggregated_result(
    task_id: str,
    pr_id: str,
    developer_id: str,
    issues: list[dict],
    summary: dict,
) -> None:
    """Stores the aggregate_node result in scan_executions + scan_issues + scan_summaries in one go."""
    scan_id = await insert_scan_execution(task_id, pr_id, execution_ms=0, developer_id=developer_id)
    if issues:
        agent = issues[0].get("agent", "static_analysis")
        await insert_scan_issues(scan_id, issues, agent)
    await insert_scan_summary(scan_id, summary.get("agent", "static_analysis"), {
        "critical": summary.get("critical", 0),
        "major":    summary.get("major", 0),
        "minor":    summary.get("minor", 0),
    })


def _jload(value, default):
    """Parses a JSONB column. Returned as-is if the driver already decoded it to dict/list,
    json.loads for a string, otherwise/on failure the default."""
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


async def fetch_scan_results_by_task(task_id: str) -> list[dict]:
    """
    Restores the scan results stored under a task_id into the Dev4 input (all_results) shape (DB relay).

    Rebuilds the data that Dev2/Dev3 saved in scan_executions / scan_issues / scan_summaries
    as a list of AgentOutput dicts per agent. Agents without issues (clean) do not
    contribute to the aggregate, so they are omitted from the result.

    Returns:
        [{"agent", "task_id", "issues": [...], "summary": {...}, "execution_ms"}, ...]
        Empty list if nothing is stored for the task_id.
    """
    async with AsyncSessionLocal() as s:
        issue_rows = (await s.execute(text("""
            SELECT se.execution_ms,
                   si.agent, si.severity, si.rule_id, si.file, si.line,
                   si.message, si.suggestion, si.similar_issues, si.issue_type,
                   si.resolution_example, si.status, si.keyword, si.sub_category,
                   si.concept_id, si.mistake_type_concept_id, si.confidence_score,
                   si.code_snippet, si.sub_keyword, si.metric_value,
                   si.learning_context, si.code_context, si.taxonomy
            FROM scan_executions se
            JOIN scan_issues si ON si.scan_id = se.id
            WHERE se.task_id = :task_id
            ORDER BY se.id
        """), {"task_id": task_id})).mappings().all()

        summary_rows = (await s.execute(text("""
            SELECT ss.agent, ss.critical, ss.major, ss.minor
            FROM scan_summaries ss
            JOIN scan_executions se ON ss.scan_id = se.id
            WHERE se.task_id = :task_id
        """), {"task_id": task_id})).mappings().all()

    by_agent: dict[str, dict] = {}
    for r in issue_rows:
        bucket = by_agent.setdefault(r["agent"], {
            "agent":        r["agent"],
            "task_id":      task_id,
            "issues":       [],
            "summary":      {"critical": 0, "major": 0, "minor": 0},
            "execution_ms": r["execution_ms"] or 0,
        })
        bucket["issues"].append({
            "severity":                r["severity"],
            "line":                    r["line"],
            "file":                    r["file"],
            "message":                 r["message"],
            "rule_id":                 r["rule_id"],
            "suggestion":              r["suggestion"],
            "issue_type":              r["issue_type"] or "Bug",
            "resolution_example":      r["resolution_example"] or "",
            "status":                  r["status"] or "Open",
            "similar_issues":          _jload(r["similar_issues"], []),
            "keyword":                 r["keyword"] or "",
            "sub_category":            r["sub_category"] or "",
            "concept_id":              r["concept_id"] or "",
            "mistake_type_concept_id": r["mistake_type_concept_id"] or "",
            "confidence_score":        r["confidence_score"] or 0.0,
            "code_snippet":            r["code_snippet"] or "",
            "sub_keyword":             r["sub_keyword"] or "",
            "metric_value":            r["metric_value"] or "",
            "learning_context":        _jload(r["learning_context"], {}),
            "code_context":            _jload(r["code_context"], {}),
            "taxonomy":                _jload(r["taxonomy"], {}),
        })

    # Overwrite summary with the aggregate table values (scan_summaries has the exact totals)
    for sr in summary_rows:
        if sr["agent"] in by_agent:
            by_agent[sr["agent"]]["summary"] = {
                "critical": sr["critical"] or 0,
                "major":    sr["major"] or 0,
                "minor":    sr["minor"] or 0,
            }

    return list(by_agent.values())


async def insert_scan_summary(scan_id: int, agent: str, summary: dict):
    async with AsyncSessionLocal() as s:
        # UPSERT: overwrite on re-scan (uses uq_scan_summaries_scan_agent)
        await s.execute(text("""
            INSERT INTO scan_summaries (scan_id, agent, critical, major, minor)
            VALUES (:scan_id, :agent, :critical, :major, :minor)
            ON CONFLICT (scan_id, agent)
            DO UPDATE SET
                critical = EXCLUDED.critical,
                major    = EXCLUDED.major,
                minor    = EXCLUDED.minor
        """), {"scan_id": scan_id, "agent": agent, **summary})
        await s.commit()
