"""Task 13 — persist.py TDD tests.

Unit tests: SQLite (in-memory / temp DB)
Integration tests: GCP Postgres transaction + rollback (requires POSTGRES_URL and psycopg2)
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from contracts import AgentOutput, Issue, SummaryCount


# ─── fixture helpers ────────────────────────────────────────────────────────────

def _make_outputs(scan_id: int = 1) -> list[AgentOutput]:
    """5 issues (3 test_verification + 2 performance) + 2 summaries."""
    tv_issues = [
        Issue(severity="Major", file="(전체)", line=None, message="커버리지 낮음", rule_id="TEST-001"),
        Issue(severity="Minor", file="src/posts.py", line=4, message="테스트 없음", rule_id="TEST-004"),
        Issue(severity="Minor", file="src/posts.py", line=16, message="테스트 없음2", rule_id="TEST-004"),
    ]
    perf_issues = [
        Issue(severity="Major", file="src/posts.py", line=7, message="N+1 쿼리", rule_id="PERF-002"),
        Issue(severity="Minor", file="src/posts.py", line=16, message="O(n^2)", rule_id="PERF-001"),
    ]
    out_tv = AgentOutput(
        task_id="demo-task-1", scan_id=scan_id, pr_id="PR-1",
        agent="test_verification", issues=tv_issues,
        summary=SummaryCount(major=1, minor=2),
        metrics={"coverage_line": 0.20}, execution_ms=100,
    )
    out_perf = AgentOutput(
        task_id="demo-task-1", scan_id=scan_id, pr_id="PR-1",
        agent="performance", issues=perf_issues,
        summary=SummaryCount(major=1, minor=1),
        metrics=None, execution_ms=100,
    )
    return [out_tv, out_perf]


# ─── unit tests (SQLite) ─────────────────────────────────────────────────────────

class TestPersistSQLite:
    """persist() function — tested with the local SQLite path isolated in a temporary file."""

    def setup_method(self):
        self._tf = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._db_path = self._tf.name
        self._tf.close()

    def teardown_method(self):
        try:
            os.unlink(self._db_path)
        except OSError:
            pass

    def _persist(self, scan_id, outputs):
        import persist as p
        orig = p.DB_PATH
        p.DB_PATH = self._db_path
        try:
            p.persist(scan_id, outputs)
        finally:
            p.DB_PATH = orig

    def _readback(self, scan_id):
        from persist import SCHEMA
        conn = sqlite3.connect(self._db_path)
        conn.executescript(SCHEMA)
        issues = conn.execute(
            "SELECT agent,severity,rule_id,file,line FROM scan_issues "
            "WHERE scan_id=? ORDER BY agent,id", (scan_id,)
        ).fetchall()
        summaries = conn.execute(
            "SELECT agent,critical,major,minor,metrics FROM scan_summaries "
            "WHERE scan_id=? ORDER BY agent", (scan_id,)
        ).fetchall()
        conn.close()
        return issues, summaries

    def test_persist_creates_scan_issues(self):
        """5 issues are INSERTed into scan_issues."""
        outputs = _make_outputs(scan_id=1)
        self._persist(1, outputs)
        issues, _ = self._readback(1)
        assert len(issues) == 5

    def test_persist_creates_scan_summaries(self):
        """Aggregates of the 2 agents are created in scan_summaries."""
        outputs = _make_outputs(scan_id=1)
        self._persist(1, outputs)
        _, summaries = self._readback(1)
        assert len(summaries) == 2

    def test_persist_summary_counts_match(self):
        """test_verification summary: major=1, minor=2 / performance: major=1, minor=1"""
        outputs = _make_outputs(scan_id=1)
        self._persist(1, outputs)
        _, summaries = self._readback(1)
        by_agent = {r[0]: r for r in summaries}
        tv = by_agent["test_verification"]
        assert tv[1] == 0  # critical
        assert tv[2] == 1  # major
        assert tv[3] == 2  # minor
        perf = by_agent["performance"]
        assert perf[2] == 1  # major
        assert perf[3] == 1  # minor

    def test_persist_roundtrips_dev2_aligned_columns(self):
        """The 5 new columns unified with Dev2 are saved to and restored from scan_issues."""
        issue = Issue(
            severity="Major", file="src/cart.py", line=8, message="N+1",
            rule_id="PERF-002",
            github_id="kskt1234",
            code_snippet="def load(uid):\n    return db.query(uid)",
            programming_language="python",
            framework="django",
            framework_version="4.2.1",
        )
        out = AgentOutput(
            task_id="t", scan_id=7, pr_id="P", agent="performance",
            issues=[issue], summary=SummaryCount(major=1),
        )
        self._persist(7, [out])
        from persist import SCHEMA
        conn = sqlite3.connect(self._db_path)
        conn.executescript(SCHEMA)
        row = conn.execute(
            "SELECT github_id, code_snippet, programming_language, framework, "
            "framework_version FROM scan_issues WHERE scan_id=7"
        ).fetchone()
        conn.close()
        assert row == ("kskt1234", "def load(uid):\n    return db.query(uid)",
                       "python", "django", "4.2.1")

    def test_persist_metrics_stored_as_json(self):
        """test_verification metrics are saved as JSON text."""
        outputs = _make_outputs(scan_id=1)
        self._persist(1, outputs)
        _, summaries = self._readback(1)
        by_agent = {r[0]: r for r in summaries}
        raw = by_agent["test_verification"][4]
        assert raw is not None
        parsed = json.loads(raw)
        assert abs(parsed["coverage_line"] - 0.20) < 0.001

    def test_persist_performance_metrics_none(self):
        """performance metrics are NULL."""
        outputs = _make_outputs(scan_id=1)
        self._persist(1, outputs)
        _, summaries = self._readback(1)
        by_agent = {r[0]: r for r in summaries}
        assert by_agent["performance"][4] is None

    def test_persist_idempotent_rerun(self):
        """Persisting twice with the same scan_id+agent does not duplicate issues (DELETE+INSERT idempotency)."""
        outputs = _make_outputs(scan_id=2)
        self._persist(2, outputs)
        self._persist(2, outputs)  # Run again
        issues, summaries = self._readback(2)
        assert len(issues) == 5   # No duplicates
        assert len(summaries) == 2

    def test_persist_empty_issues(self):
        """A summary row is created even for an AgentOutput without issues."""
        out = AgentOutput(
            task_id="t", scan_id=3, pr_id="P",
            agent="performance", issues=[],
            summary=SummaryCount(), metrics=None, execution_ms=0,
        )
        self._persist(3, [out])
        issues, summaries = self._readback(3)
        assert len(issues) == 0
        assert len(summaries) == 1


# ─── integration tests (GCP Postgres, transaction+rollback) ──────────────────────

psycopg2 = pytest.importorskip("psycopg2", reason="psycopg2 미설치 — 통합 테스트 스킵")


def _pg_url():
    url = os.getenv("POSTGRES_URL")
    if url:
        return url
    env = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
    if os.path.exists(env):
        for line in open(env, encoding="utf-8"):
            line = line.strip()
            if line.startswith("POSTGRES_URL="):
                return line.split("=", 1)[1]
    return None


@pytest.fixture(scope="module")
def pg_conn():
    url = _pg_url()
    if not url:
        pytest.skip("POSTGRES_URL 없음 — GCP 통합 테스트 스킵")
    import psycopg2 as pg2
    conn = pg2.connect(url, connect_timeout=10)
    yield conn
    conn.rollback()
    conn.close()


class TestPersistPGIntegration:
    """GCP Postgres — a full rollback guarantees 0 changes to the shared DB."""

    def test_persist_pg_five_issues_two_summaries(self, pg_conn):
        """persist_pg → checks 5 scan_issues rows + 2 scan_summaries rows, leaving no trace after the rollback."""
        from persist import persist_pg

        outputs = _make_outputs(scan_id=0)  # scan_id is replaced below
        uid = str(uuid.uuid4())

        with pg_conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users(user_id, name) VALUES(%s, %s)",
                (uid, "dev3_test_persist (rollback)"),
            )
            cur.execute(
                "INSERT INTO scan_executions(task_id, pr_id, user_id) "
                "VALUES(%s, %s, %s) RETURNING id",
                ("task-persist-test", "PR-persist-test", uid),
            )
            scan_id = cur.fetchone()[0]

        # Replace the scan_id in AgentOutput with the one actually issued
        real_outputs = _make_outputs(scan_id=scan_id)

        persist_pg(scan_id, real_outputs, conn=pg_conn)

        with pg_conn.cursor() as cur:
            cur.execute(
                "SELECT agent,severity,rule_id FROM scan_issues "
                "WHERE scan_id=%s ORDER BY agent,id",
                (scan_id,),
            )
            issues = cur.fetchall()
            cur.execute(
                "SELECT agent,critical,major,minor,metrics FROM scan_summaries "
                "WHERE scan_id=%s ORDER BY agent",
                (scan_id,),
            )
            summaries = cur.fetchall()

        pg_conn.rollback()  # 0 changes to the shared DB

        # Verify
        assert len(issues) == 5, f"expected 5 scan_issues rows, actual {len(issues)}"
        assert len(summaries) == 2, f"expected 2 scan_summaries rows, actual {len(summaries)}"
        agents_in_issues = {r[0] for r in issues}
        assert agents_in_issues == {"test_verification", "performance"}
        agents_in_summaries = {r[0] for r in summaries}
        assert agents_in_summaries == {"test_verification", "performance"}

    def test_persist_pg_summary_values(self, pg_conn):
        """persist_pg → correct summary critical/major/minor + metrics values."""
        from persist import persist_pg

        uid = str(uuid.uuid4())
        with pg_conn.cursor() as cur:
            cur.execute("INSERT INTO users(user_id, name) VALUES(%s,%s)",
                        (uid, "dev3_test_summary (rollback)"))
            cur.execute(
                "INSERT INTO scan_executions(task_id, pr_id, user_id) "
                "VALUES(%s,%s,%s) RETURNING id",
                ("task-summary-test", "PR-summary-test", uid),
            )
            scan_id = cur.fetchone()[0]

        real_outputs = _make_outputs(scan_id=scan_id)
        persist_pg(scan_id, real_outputs, conn=pg_conn)

        with pg_conn.cursor() as cur:
            cur.execute(
                "SELECT agent,critical,major,minor,metrics FROM scan_summaries "
                "WHERE scan_id=%s ORDER BY agent",
                (scan_id,),
            )
            rows = cur.fetchall()

        pg_conn.rollback()

        by_agent = {r[0]: r for r in rows}
        tv = by_agent["test_verification"]
        assert tv[1] == 0 and tv[2] == 1 and tv[3] == 2  # critical/major/minor
        assert tv[4] is not None  # metrics jsonb
        assert by_agent["performance"][4] is None  # performance metrics = NULL
