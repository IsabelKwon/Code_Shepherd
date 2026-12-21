"""review_issue DB adapter — GCP Cloud SQL (PostgreSQL) or SQLite mock.

INSERTs only when ENABLE_DB_WRITE=true (default false — no INSERTs during eval/development).
Connection priority: DB_HOST/PORT/NAME/USER/PASSWORD > POSTGRES_URL
Otherwise → SQLite mock (tests/.dev3_mock.db).

An INSERT failure must not stop the pipeline — log and continue.
Never print key values to the log.
"""
from __future__ import annotations

import logging
import os
import re
import sqlite3
from pathlib import Path

from contracts import Finding

log = logging.getLogger(__name__)

_MOCK_DB_PATH = Path(__file__).parent.parent.parent / "tests" / ".dev3_mock.db"

# ── settings ────────────────────────────────────────────────────────────────

_SEVERITY_MAP: dict[str, str] = {
    "Major": "medium",
    "Minor": "low",
    "Info": "low",
    "Critical": "critical",
}

# (keyword (Korean), sub_category (English issue name)) — team standard format
_RULE_MAP: dict[str, tuple[str, str]] = {
    "CONV-API-001": ("동기 HTTP 호출",       "Async Sync HTTP Call - Event Loop Blocking"),
    "CONV-TIME-002": ("타임존 불일치",        "Timezone Mismatch - Non-Standard Datetime"),
    "CONV-LOG-003": ("비구조적 로깅",        "Unstructured Logging - Missing Structured Logger"),
    "CONV-DB-004": ("performance",            "N+1 query"),
    "CONV-DEP-005": ("금지 의존성",          "Prohibited Dependency - Unapproved Library"),
    "CONV-ERR-006": ("예외 무음 처리",       "Silent Exception - Missing Error Reporting"),
    "CONV-CFG-007": ("환경변수 직접 접근",   "Config Access - Direct Env Variable Usage"),
    "CONV-SQL-008": ("security",              "SQL Injection"),
    "CONV-SEC-010": ("security",              "Clickjacking"),
    "CONV-PERF-009": ("performance",          "Time Complexity"),
    "CONV-MEM-011": ("memory_leak",           "Unbounded Collection Growth"),
}

# backward-compat: test_all_8_rules_in_keyword_map
_KEYWORD_MAP: dict[str, str] = {k: v[0] for k, v in _RULE_MAP.items()}

_SUGGESTION_MAP: dict[str, str] = {
    "CONV-API-001": "[CONV-API-001] async 함수 내에서는 httpx.AsyncClient 를 사용하세요. requests 동기 호출은 이벤트루프를 블로킹합니다.",
    "CONV-TIME-002": "[CONV-TIME-002] datetime.now()/utcnow() 대신 common.timeutil.now() 를 사용하세요. TZ 불일치를 방지합니다.",
    "CONV-LOG-003": "[CONV-LOG-003] print()/f-string 로깅 대신 struct_logger.log(event=...) 를 사용하세요. PII 마스킹 필터가 구조적 로거에만 적용됩니다.",
    "CONV-DB-004": "[CONV-DB-004] 루프 내 ORM/쿼리 호출을 일괄 조회(bulk fetch)로 변경하세요.",
    "CONV-DEP-005": "[CONV-DEP-005] lodash 대신 사내 ts-stdlib 를 사용하세요.",
    "CONV-ERR-006": "[CONV-ERR-006] bare except/pass 대신 errors.report(err_code=...) 를 사용하세요.",
    "CONV-CFG-007": "[CONV-CFG-007] os.getenv() 직접 호출 대신 config.from_env() 검증 로더를 사용하세요.",
    "CONV-SQL-008": "[CONV-SQL-008] f-string SQL 조립 대신 파라미터 바인딩(%s 또는 ?)을 사용하세요.",
    "CONV-SEC-010": "[CONV-SEC-010] XFrameOptionsMiddleware를 MIDDLEWARE에 등록하고 X_FRAME_OPTIONS='DENY'를 설정하세요.",
    "CONV-PERF-009": "[CONV-PERF-009] O(N²) 직접 구현 대신 sorted()/set 변환 또는 DB ORDER BY를 사용하세요.",
    "CONV-MEM-011": "[CONV-MEM-011] 무한히 커지는 자료구조(list/dict/cache/queue)에 maxsize/TTL/eviction 정책을 추가하세요. deque(maxlen=N), lru_cache(maxsize=N), Queue(maxsize=N), TTLCache 등을 활용하세요.",
}

_PLACEHOLDER_MARKERS = ("password@host", "@host:", "user:password", "YOUR_PASSWORD",
                        "://user:****@host", "@host:5432/dbname")

_MOCK_SCHEMA = """
CREATE TABLE IF NOT EXISTS review_issue (
    id                   TEXT PRIMARY KEY DEFAULT (lower(hex(randomblob(16)))),
    pull_request_id      TEXT,
    user_id              TEXT,
    github_id            TEXT,
    agent                TEXT,
    severity             TEXT,
    keyword              TEXT,
    sub_category         TEXT,
    code_context         TEXT,
    code_snippet         TEXT,
    suggestion           TEXT,
    programming_language TEXT,
    framework            TEXT,
    framework_version    TEXT,
    name_of_function     TEXT,
    created_at           TEXT DEFAULT (datetime('now'))
);
"""

# Pattern for extracting def from the diff
_DEF_RE = re.compile(r"^[+ ]?\s*(?:async\s+)?def\s+(\w+)\s*\(")
_HUNK_DEF_RE = re.compile(r"^@@.*?@@\s+(?:async\s+)?def\s+(\w+)")


# ── connection ───────────────────────────────────────────────────────────────

def _pg_dsn_kwargs() -> dict | None:
    """DSN based on DB_HOST first, then tries POSTGRES_URL. None on failure."""
    host = os.getenv("DB_HOST", "")
    if host:
        return {
            "host": host,
            "port": int(os.getenv("DB_PORT", "5432")),
            "dbname": os.getenv("DB_NAME", ""),
            "user": os.getenv("DB_USER", ""),
            "password": os.getenv("DB_PASSWORD", ""),
            "sslmode": "require",
        }
    url = os.getenv("POSTGRES_URL", "")
    if url and not any(m in url for m in _PLACEHOLDER_MARKERS):
        return {"dsn": url}
    return None


def check_pg_connection() -> tuple[bool, str]:
    """DB connection check + SELECT 1 test. (Does not print values to the log.)"""
    kwargs = _pg_dsn_kwargs()
    if kwargs is None:
        return False, "DB connection not configured (set DB_HOST or valid POSTGRES_URL)"
    try:
        import psycopg2  # noqa: PLC0415
        conn = psycopg2.connect(connect_timeout=5, **kwargs)
        cur = conn.cursor()
        cur.execute("SELECT 1")
        conn.close()
        return True, "OK"
    except ImportError:
        return False, "psycopg2 not installed — add psycopg2-binary to requirements.txt"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: (connection details redacted)"


def _is_real_db_available() -> bool:
    ok, _ = check_pg_connection()
    return ok


# ── code extraction helpers ───────────────────────────────────────────────────

def _code_snippet(evidence_lines: list[str]) -> str:
    """Removes the +/- prefix from evidence_lines → plain code."""
    return "\n".join(
        line[1:] if line and line[0] in "+-" else line
        for line in evidence_lines
    )


def _name_of_function(evidence_lines: list[str], diff: str = "") -> str | None:
    """Extracts the name of the function the violating line belongs to. Tries evidence, then the diff context."""
    # 1. evidence_lines contains the def declaration directly (newly added function)
    for line in evidence_lines:
        m = _DEF_RE.match(line)
        if m:
            return m.group(1)

    if not diff:
        return None

    # 2. Scan the whole diff: the last def just before the first evidence line
    evidence_set = set(evidence_lines)
    last_def: str | None = None
    for line in diff.splitlines():
        hunk_m = _HUNK_DEF_RE.match(line)
        if hunk_m:
            last_def = hunk_m.group(1)
            continue
        def_m = _DEF_RE.match(line)
        if def_m:
            last_def = def_m.group(1)
            continue
        if line in evidence_set:
            return last_def

    return last_def


# ── row value builder ────────────────────────────────────────────────────────

def _build_row(finding: Finding, pr_number: int, repository: str,
               github_id: str | None, diff: str = "") -> dict:
    evidence = finding.evidence_lines or []
    keyword, sub_cat = _RULE_MAP.get(finding.rule_id, (finding.rule_id, finding.rule_id))
    return {
        "github_id": github_id,
        "agent": "dev3",
        "severity": _SEVERITY_MAP.get(finding.severity, finding.severity.lower()),
        "keyword": keyword,
        "sub_category": sub_cat,
        "code_context": "\n".join(evidence),
        "code_snippet": _code_snippet(evidence),
        "suggestion": _SUGGESTION_MAP.get(finding.rule_id, finding.rule_quote or ""),
        "programming_language": "python",
        "framework": None,
        "framework_version": None,
        "name_of_function": _name_of_function(evidence, diff),
    }


# ── SQLite mock ──────────────────────────────────────────────────────────────

def _mock_conn(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or _MOCK_DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.executescript(_MOCK_SCHEMA)
    return conn


def _mock_insert(row: dict, pr_number: int, repository: str,
                 db_path: Path | None = None) -> None:
    conn = _mock_conn(db_path)
    try:
        conn.execute(
            """INSERT INTO review_issue
               (github_id, agent, severity, keyword, sub_category,
                code_context, code_snippet, suggestion, programming_language,
                framework, framework_version, name_of_function)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                row["github_id"], row["agent"], row["severity"],
                row["keyword"], row["sub_category"], row["code_context"],
                row["code_snippet"], row["suggestion"], row["programming_language"],
                row["framework"], row["framework_version"], row["name_of_function"],
            ),
        )
        conn.commit()
    finally:
        conn.close()


# ── GCP PostgreSQL ────────────────────────────────────────────────────────────

def _pg_insert(row: dict, pr_number: int, repository: str) -> None:
    import psycopg2  # noqa: PLC0415

    kwargs = _pg_dsn_kwargs()
    if kwargs is None:
        raise RuntimeError("DB connection not configured")

    conn = psycopg2.connect(connect_timeout=10, **kwargs)
    try:
        with conn.cursor() as cur:
            # 1. pull_request_id + user_id: pull_requests subquery
            cur.execute(
                "SELECT id, user_id FROM pull_requests "
                "WHERE github_pr_number = %s AND repository_full_name = %s LIMIT 1",
                (pr_number, repository),
            )
            pr_row = cur.fetchone()
            pull_request_id = str(pr_row[0]) if pr_row else None
            user_id = str(pr_row[1]) if pr_row else None

            # 2. If there is no user_id, fill it in from github_id → users table
            if user_id is None and row.get("github_id"):
                cur.execute(
                    "SELECT user_id FROM users WHERE github_id = %s LIMIT 1",
                    (row["github_id"],),
                )
                u_row = cur.fetchone()
                user_id = str(u_row[0]) if u_row else None

            cur.execute(
                "INSERT INTO review_issue "
                "(pull_request_id, user_id, github_id, agent, severity, keyword, sub_category, "
                "code_context, code_snippet, suggestion, programming_language, "
                "framework, framework_version, name_of_function) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    pull_request_id, user_id,
                    row["github_id"], row["agent"], row["severity"],
                    row["keyword"], row["sub_category"], row["code_context"],
                    row["code_snippet"], row["suggestion"], row["programming_language"],
                    row["framework"], row["framework_version"], row["name_of_function"],
                ),
            )
        conn.commit()
    finally:
        conn.close()


# ── public API ───────────────────────────────────────────────────────────────

def _clear_existing_issues(pr_number: int, repository: str,
                           use_real: bool, mock_db_path: Path | None) -> None:
    """Deletes existing review_issue rows of the same PR — prevents duplicates on re-review."""
    try:
        if use_real:
            import psycopg2  # noqa: PLC0415
            kwargs = _pg_dsn_kwargs()
            if kwargs is None:
                return
            conn = psycopg2.connect(connect_timeout=10, **kwargs)
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "DELETE FROM review_issue WHERE pull_request_id = ("
                        "SELECT id FROM pull_requests "
                        "WHERE github_pr_number = %s AND repository_full_name = %s LIMIT 1)",
                        (pr_number, repository),
                    )
                conn.commit()
            finally:
                conn.close()
        else:
            conn = _mock_conn(mock_db_path)
            try:
                conn.execute(
                    "DELETE FROM review_issue WHERE pull_request_id = ?",
                    (str(pr_number),),
                )
                conn.commit()
            finally:
                conn.close()
        log.info("db_adapter: cleared existing issues pr=%s repo=%s", pr_number, repository)
    except Exception as exc:  # noqa: BLE001
        log.warning("db_adapter: clear failed pr=%s: %s", pr_number, type(exc).__name__)


def insert_review_issues(
    findings: list[Finding],
    pr_number: int,
    repository: str,
    github_id: str | None = None,
    diff: str = "",
    _mock_db_path: Path | None = None,
) -> None:
    """violation findings → review_issue INSERT. No-op if ENABLE_DB_WRITE=false.

    An INSERT failure must not stop the pipeline (exception swallowed, log only).
    """
    if os.getenv("ENABLE_DB_WRITE", "false").lower() != "true":
        return

    use_real = _is_real_db_available()
    _clear_existing_issues(pr_number, repository, use_real, _mock_db_path)
    for finding in findings:
        if finding.verdict != "violation":
            continue
        row = _build_row(finding, pr_number, repository, github_id, diff)
        try:
            if use_real:
                _pg_insert(row, pr_number, repository)
            else:
                _mock_insert(row, pr_number, repository, _mock_db_path)
            log.info("db_adapter: inserted rule_id=%s pr=%s repo=%s",
                     finding.rule_id, pr_number, repository)
        except Exception as exc:  # noqa: BLE001 — the pipeline continues if the INSERT fails
            log.warning("db_adapter: insert failed rule_id=%s: %s",
                        finding.rule_id, type(exc).__name__)
