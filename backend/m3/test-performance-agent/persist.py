"""DB storage — scan_issues INSERT + scan_summaries UPSERT.

Local demo: SQLite (dev3_demo.db) — works without credentials.
GCP production: persist_pg(scan_id, outputs, conn=None) — uses POSTGRES_URL (.env).

Dev1 creates the scan_executions row; Dev3 only adds child rows with the given scan_id.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dev3_demo.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS scan_executions (
    id           INTEGER PRIMARY KEY,
    task_id      TEXT NOT NULL,
    pr_id        TEXT,
    developer_id TEXT,
    scanned_at   TEXT DEFAULT (datetime('now')),
    execution_ms INTEGER
);
CREATE TABLE IF NOT EXISTS scan_issues (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id    INTEGER NOT NULL REFERENCES scan_executions(id),
    agent      TEXT NOT NULL CHECK(agent IN
                 ('static_analysis','security_scan','test_verification','performance')),
    severity   TEXT NOT NULL CHECK(severity IN ('Critical','Major','Minor')),
    rule_id    TEXT NOT NULL,
    file       TEXT,
    line       INTEGER,
    message    TEXT,
    suggestion TEXT,
    keyword      TEXT,
    sub_category TEXT,
    code_context TEXT,
    github_id            TEXT,
    code_snippet         TEXT,
    programming_language TEXT,
    framework            TEXT,
    framework_version    TEXT
);
CREATE TABLE IF NOT EXISTS scan_summaries (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id  INTEGER NOT NULL REFERENCES scan_executions(id),
    agent    TEXT NOT NULL CHECK(agent IN
               ('static_analysis','security_scan','test_verification','performance')),
    critical INTEGER DEFAULT 0,
    major    INTEGER DEFAULT 0,
    minor    INTEGER DEFAULT 0,
    metrics  TEXT,
    UNIQUE(scan_id, agent)
);
CREATE TABLE IF NOT EXISTS review_results (
    owner      TEXT NOT NULL,
    repo       TEXT NOT NULL,
    pr_number  INTEGER NOT NULL,
    verdict    TEXT NOT NULL,
    comment    TEXT,
    issues     TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (owner, repo, pr_number)
);
"""


def _conn():
    c = sqlite3.connect(DB_PATH)
    c.executescript(SCHEMA)
    return c


def persist(scan_id: int, outputs, inp=None) -> None:
    """Local SQLite storage. Creates scan_executions only when inp is given."""
    conn = _conn()
    if inp is not None:
        conn.execute(
            "INSERT OR IGNORE INTO scan_executions(id, task_id, pr_id, developer_id) VALUES(?,?,?,?)",
            (scan_id, inp.task_id, inp.pr_id, inp.developer.id),
        )
    conn.execute("DELETE FROM scan_issues WHERE scan_id=?", (scan_id,))
    for out in outputs:
        for i in out.issues:
            conn.execute(
                """INSERT INTO scan_issues
                   (scan_id,agent,severity,rule_id,file,line,message,suggestion,
                    keyword,sub_category,code_context,
                    github_id,code_snippet,programming_language,framework,framework_version)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (scan_id, out.agent, i.severity, i.rule_id, i.file, i.line,
                 i.message, i.suggestion, i.keyword,
                 i.sub_category, i.code_context,
                 i.github_id, i.code_snippet, i.programming_language,
                 i.framework, i.framework_version),
            )
        s = out.summary
        conn.execute(
            """INSERT INTO scan_summaries(scan_id,agent,critical,major,minor,metrics)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(scan_id,agent) DO UPDATE SET
                 critical=excluded.critical, major=excluded.major,
                 minor=excluded.minor, metrics=excluded.metrics""",
            (scan_id, out.agent, s.critical, s.major, s.minor,
             json.dumps(out.metrics) if out.metrics else None),
        )
    conn.commit()
    conn.close()


def _readback(scan_id: int):
    conn = _conn()
    issues = conn.execute(
        "SELECT agent,severity,rule_id,file,line FROM scan_issues "
        "WHERE scan_id=? ORDER BY agent,id",
        (scan_id,),
    ).fetchall()
    summaries = conn.execute(
        "SELECT agent,critical,major,minor,metrics FROM scan_summaries "
        "WHERE scan_id=? ORDER BY agent",
        (scan_id,),
    ).fetchall()
    conn.close()
    return issues, summaries


# ════════════════════════════════════════════════════════════════════
# Save/fetch review results — keeps the {verdict, comment, issues} produced by m3 /review.
# UPSERT by (owner, repo, pr_number). The frontend (GET /review) reads and displays it.
# Separate from scan_issues: it must hold verdict and comment, so it uses its own table.
# ════════════════════════════════════════════════════════════════════

def save_review(owner, repo, pr_number, verdict, comment, issues) -> None:
    """UPSERTs one review result with the key (owner, repo, pr_number)."""
    conn = _conn()
    try:
        conn.execute(
            """INSERT INTO review_results(owner,repo,pr_number,verdict,comment,issues)
               VALUES(?,?,?,?,?,?)
               ON CONFLICT(owner,repo,pr_number) DO UPDATE SET
                 verdict=excluded.verdict, comment=excluded.comment,
                 issues=excluded.issues, created_at=datetime('now')""",
            (owner, repo, int(pr_number), verdict, comment,
             json.dumps(issues, ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()


def get_review(owner, repo, pr_number):
    """Returns a saved review result as a dict. None if there is none."""
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT verdict, comment, issues FROM review_results "
            "WHERE owner=? AND repo=? AND pr_number=?",
            (owner, repo, int(pr_number)),
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    verdict, comment, issues_json = row
    return {
        "verdict": verdict,
        "comment": comment or "",
        "issues": json.loads(issues_json) if issues_json else [],
    }


# ════════════════════════════════════════════════════════════════════
# GCP production path — PostgreSQL (psycopg2). Connects with POSTGRES_URL (.env).
# Does not create scan_executions rows (Dev1's responsibility). Only child rows with the given scan_id.
# When conn is injected, the caller controls the commit (tests can roll back).
# ════════════════════════════════════════════════════════════════════

PG_SCAN_SUMMARIES_DDL = """
CREATE TABLE IF NOT EXISTS scan_summaries (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scan_id   bigint NOT NULL REFERENCES scan_executions(id) ON DELETE CASCADE,
    agent     text NOT NULL CHECK (agent IN
                ('static_analysis','security_scan','test_verification','performance')),
    critical  int NOT NULL DEFAULT 0,
    major     int NOT NULL DEFAULT 0,
    minor     int NOT NULL DEFAULT 0,
    metrics   jsonb,
    CONSTRAINT uq_scan_summaries_scan_agent UNIQUE (scan_id, agent)
);
"""


def _pg_url() -> str | None:
    url = os.getenv("POSTGRES_URL")
    if url:
        return url
    env = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if os.path.exists(env):
        for line in open(env, encoding="utf-8"):
            line = line.strip()
            if line.startswith("POSTGRES_URL="):
                return line.split("=", 1)[1]
    return None


def ensure_scan_summaries(conn) -> None:
    """Creates scan_summaries if it does not exist (agreed DDL, IF NOT EXISTS)."""
    with conn.cursor() as cur:
        cur.execute(PG_SCAN_SUMMARIES_DDL)


def persist_pg(scan_id: int, outputs, conn=None) -> None:
    """GCP Postgres: scan_issues INSERT + scan_summaries UPSERT.

    When conn is injected, the caller controls the commit (tests can roll back).
    Otherwise connects + commits + closes on its own.
    """
    import psycopg2
    from psycopg2.extras import Json

    own = conn is None
    if own:
        conn = psycopg2.connect(_pg_url(), connect_timeout=10)
    try:
        ensure_scan_summaries(conn)
        with conn.cursor() as cur:
            for out in outputs:
                cur.execute(
                    "DELETE FROM scan_issues WHERE scan_id=%s AND agent=%s",
                    (scan_id, out.agent),
                )
                for i in out.issues:
                    cur.execute(
                        """INSERT INTO scan_issues
                           (scan_id,agent,severity,rule_id,file,line,message,suggestion)
                           VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (scan_id, out.agent, i.severity, i.rule_id, i.file, i.line,
                         i.message, i.suggestion),
                    )
                s = out.summary
                cur.execute(
                    """INSERT INTO scan_summaries(scan_id,agent,critical,major,minor,metrics)
                       VALUES(%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (scan_id,agent) DO UPDATE SET
                         critical=excluded.critical, major=excluded.major,
                         minor=excluded.minor, metrics=excluded.metrics""",
                    (scan_id, out.agent, s.critical, s.major, s.minor,
                     Json(out.metrics) if out.metrics else None),
                )
        if own:
            conn.commit()
    finally:
        if own:
            conn.close()


if __name__ == "__main__":
    import asyncio
    from main import run

    # Demo run: fixture input → run(store=False) → persist()
    from contracts import Dev3Input, RepoInfo, Developer

    inp = Dev3Input(
        task_id="demo-task-persist",
        scan_id=99,
        pr_id="PR-demo",
        pr_diff="",
        repo=RepoInfo(clone_url="", commit_sha=""),
        developer=Developer(id="dev_01"),
    )
    repo = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "tests", "fixtures", "sample_repo")
    outputs = asyncio.run(run(inp, repo_path=repo, store=False))
    persist(inp.scan_id, outputs)
    issues, summaries = _readback(inp.scan_id)
    print(f"[DB readback] scan_id={inp.scan_id}  ({DB_PATH})")
    print(f"-- scan_issues ({len(issues)} rows) --")
    for r in issues:
        print("  ", r)
    print(f"-- scan_summaries ({len(summaries)} rows) --")
    for r in summaries:
        print("  ", r)
