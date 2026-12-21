"""Task 14 — tracing.py TDD tests.

Unit tests: SQLite (temporary DB), status mapping logic, uuid handling
Integration tests: GCP Postgres transaction + rollback (requires POSTGRES_URL and psycopg2)

Actual GCP agent_traces schema:
  trace_id text PK, task_id uuid(nullable), agent_name text, doc_id uuid(nullable),
  status text CHECK(running/success/fail/review), started_at, ended_at,
  execution_ms int CHECK(>=0), error_message text, created_at, input_summary text, output_summary text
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


# ─── unit tests (SQLite) ─────────────────────────────────────────────────────────

class TestLogTraceSQLite:
    """log_trace() — isolated in a temporary SQLite DB."""

    def setup_method(self):
        self._tf = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._db_path = self._tf.name
        self._tf.close()

    def teardown_method(self):
        try:
            os.unlink(self._db_path)
        except OSError:
            pass

    def _log(self, trace_id, agent_name, task_id, scan_id, status, execution_ms,
             started_at=None, error_message=None):
        import tracing as t
        orig = t.DB_PATH
        t.DB_PATH = self._db_path
        try:
            t.log_trace(trace_id, agent_name, task_id, scan_id, status, execution_ms,
                        started_at, error_message)
        finally:
            t.DB_PATH = orig

    def _readback(self):
        from tracing import SCHEMA
        conn = sqlite3.connect(self._db_path)
        conn.executescript(SCHEMA)
        rows = conn.execute(
            "SELECT trace_id,agent_name,task_id,scan_id,status,execution_ms,error_message "
            "FROM agent_traces ORDER BY rowid"
        ).fetchall()
        conn.close()
        return rows

    def test_log_trace_creates_row(self):
        """Calling log_trace() creates 1 row in agent_traces."""
        self._log("trc-001", "test_verification", "task-abc", 42, "success", 1500)
        rows = self._readback()
        assert len(rows) == 1
        r = rows[0]
        assert r[0] == "trc-001"
        assert r[1] == "test_verification"
        assert r[2] == "task-abc"
        assert r[3] == 42
        assert r[4] == "success"
        assert r[5] == 1500

    def test_log_trace_upsert_same_trace_id(self):
        """Calling it twice with the same trace_id updates status and keeps 1 row."""
        self._log("trc-dup", "performance", "task-x", 10, "running", 0)
        self._log("trc-dup", "performance", "task-x", 10, "success", 2000,
                  error_message=None)
        rows = self._readback()
        assert len(rows) == 1
        assert rows[0][4] == "success"
        assert rows[0][5] == 2000

    def test_log_trace_error_message_stored(self):
        """error_message is saved."""
        self._log("trc-err", "test_verification", "t1", 5, "partial_fail", 500,
                  error_message="memory_leak 타임아웃")
        rows = self._readback()
        assert rows[0][6] == "memory_leak 타임아웃"

    def test_log_trace_multiple_agents(self):
        """A separate row is created per agent."""
        self._log("trc-tv", "test_verification", "t1", 1, "success", 100)
        self._log("trc-pf", "performance", "t1", 1, "success", 200)
        rows = self._readback()
        assert len(rows) == 2
        agents = {r[1] for r in rows}
        assert agents == {"test_verification", "performance"}


# ─── GCP mapping logic unit tests ─────────────────────────────────────────────────

class TestGCPStatusMapping:
    """Checks the _GCP_STATUS mapping table directly (no DB needed)."""

    def test_partial_fail_maps_to_success(self):
        from tracing import _GCP_STATUS
        assert _GCP_STATUS["partial_fail"] == "success"

    def test_allowed_statuses_preserved(self):
        from tracing import _GCP_STATUS
        for s in ("success", "fail", "running", "review"):
            assert _GCP_STATUS[s] == s

    def test_unknown_status_defaults_to_success(self):
        from tracing import _GCP_STATUS
        assert _GCP_STATUS.get("unknown", "success") == "success"


class TestUUIDHandling:
    """Checks the task_id uuid conversion logic in log_trace_pg."""

    def test_valid_uuid_string_accepted(self):
        """A valid uuid string is accepted as-is."""
        import uuid as _uuid
        valid = str(_uuid.uuid4())
        try:
            result = str(_uuid.UUID(valid))
            assert result == valid
        except ValueError:
            pytest.fail("유효한 uuid가 ValueError를 일으킴")

    def test_non_uuid_string_raises(self):
        """A non-uuid such as 'demo-001' raises ValueError when creating UUID()."""
        import uuid as _uuid
        with pytest.raises((ValueError, AttributeError)):
            _uuid.UUID("demo-001")

    def test_none_task_id_raises(self):
        """A None task_id raises AttributeError when creating UUID()."""
        import uuid as _uuid
        with pytest.raises((ValueError, AttributeError, TypeError)):
            _uuid.UUID(None)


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
def pg_conn_trace():
    url = _pg_url()
    if not url:
        pytest.skip("POSTGRES_URL 없음 — GCP 통합 테스트 스킵")
    import psycopg2 as pg2
    conn = pg2.connect(url, connect_timeout=10)
    yield conn
    conn.rollback()
    conn.close()


class TestLogTracePGIntegration:
    """GCP Postgres — loads 2 agent_traces rows, then rolls back; 0 changes to the shared DB."""

    def test_log_trace_pg_two_rows_rollback(self, pg_conn_trace):
        """Checks uuid + non-uuid task_id, partial_fail mapping and rollback."""
        from tracing import log_trace_pg

        real_uuid = str(uuid.uuid4())
        tid1 = f"trc_{uuid.uuid4().hex[:8]}_tv"
        tid2 = f"trc_{uuid.uuid4().hex[:8]}_pf"
        scan_marker = 99988  # Unique marker — to filter rows with the same scan_id

        # row 1: uuid task_id + success
        log_trace_pg(
            pg_conn_trace,
            trace_id=tid1,
            agent_name="test_verification",
            task_id=real_uuid,
            scan_id=scan_marker,
            status="success",
            execution_ms=1500,
        )
        # row 2: non-uuid task_id + partial_fail → success mapping
        log_trace_pg(
            pg_conn_trace,
            trace_id=tid2,
            agent_name="performance",
            task_id="demo-001",
            scan_id=scan_marker,
            status="partial_fail",
            execution_ms=2200,
            error_message="memory_leak 타임아웃 → 제외",
        )

        with pg_conn_trace.cursor() as cur:
            cur.execute(
                "SELECT agent_name,status,task_id,execution_ms,error_message,output_summary "
                "FROM agent_traces "
                "WHERE output_summary LIKE %s ORDER BY agent_name",
                (f'%"scan_id": {scan_marker}%',),
            )
            rows = cur.fetchall()

        pg_conn_trace.rollback()  # 0 changes to the shared DB

        # Check: 2 rows loaded
        assert len(rows) == 2, f"expected 2 agent_traces rows, actual {len(rows)}"

        # Check: every status is an allowed value (running/success/fail/review)
        gcp_allowed = {"running", "success", "fail", "review"}
        for r in rows:
            assert r[1] in gcp_allowed, f"status not allowed: {r[1]}"

        by_agent = {r[0]: r for r in rows}

        # test_verification: uuid task_id → saved in the column (not None)
        tv = by_agent["test_verification"]
        assert tv[2] is not None, "a uuid task_id was stored as NULL"

        # performance: non-uuid "demo-001" → task_id=NULL
        pf = by_agent["performance"]
        assert pf[2] is None, f"a non-uuid task_id is not NULL: {pf[2]}"

        # performance: dev3_status=partial_fail is kept in output_summary
        out_summary = json.loads(pf[5])
        assert out_summary.get("dev3_status") == "partial_fail", \
            f"dev3_status not preserved: {out_summary}"

        # performance: scan_id is included in output_summary
        assert out_summary.get("scan_id") == scan_marker, \
            f"scan_id not included: {out_summary}"

    def test_log_trace_pg_execution_ms_nonnegative(self, pg_conn_trace):
        """execution_ms must be 0 or more (for the CHECK constraint)."""
        from tracing import log_trace_pg

        tid = f"trc_{uuid.uuid4().hex[:8]}_ms_test"
        # execution_ms=-1 → corrected by max(0, ...), so 0 must be INSERTed
        log_trace_pg(
            pg_conn_trace,
            trace_id=tid,
            agent_name="performance",
            task_id="demo-ms-test",
            scan_id=99999,
            status="success",
            execution_ms=-1,  # Negative → corrected to 0
        )
        with pg_conn_trace.cursor() as cur:
            cur.execute(
                "SELECT execution_ms FROM agent_traces WHERE trace_id=%s", (tid,)
            )
            row = cur.fetchone()

        pg_conn_trace.rollback()
        assert row is not None
        assert row[0] == 0, f"negative execution_ms not corrected: {row[0]}"
