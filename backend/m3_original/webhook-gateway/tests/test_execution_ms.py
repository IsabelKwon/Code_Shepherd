"""Bug §3.6 — is execution_ms (analysis time) saved to scan_executions?

Isolated unit tests: checked with a fake connection (Fake conn), without a real DB.
  1) does _persist_to_db include execution_ms in the scan_executions INSERT
  2) does process_pr measure the analysis time and pass it to _persist_to_db
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import gateway
from registry import PRContext


# ─── fake DB connection (psycopg2 not needed) ───────────────────────────────────
class _FakeCursor:
    def __init__(self, calls):
        self._calls = calls

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self._calls.append((sql, params))

    def fetchone(self):
        return (999,)  # scan_executions.id


class _FakeConn:
    def __init__(self):
        self.calls: list = []
        self.committed = False

    def cursor(self):
        return _FakeCursor(self.calls)

    def commit(self):
        self.committed = True

    def close(self):
        pass


def _ctx() -> PRContext:
    return PRContext(
        repo_full_name="owner/repo", clone_url="https://x.git",
        pr_number=7, commit_sha="sha", branch="feature", author="junior",
    )


# ─── 1) the INSERT includes execution_ms ────────────────────────────────────────
def test_scan_executions_insert_includes_execution_ms():
    conn = _FakeConn()
    results = {"test_verification_and_performance": []}

    scan_id = gateway._persist_to_db(_ctx(), results, [], execution_ms=1234, conn=conn)

    assert scan_id == 999
    insert_sql, params = conn.calls[0]          # First call = scan_executions INSERT
    assert "scan_executions" in insert_sql
    assert "execution_ms" in insert_sql
    assert 1234 in params


# ─── 2) process_pr measures the time and passes it on ───────────────────────────
def test_process_pr_measures_and_passes_execution_ms(monkeypatch):
    captured: dict = {}

    monkeypatch.setattr(gateway, "clone_repo", lambda ctx: "/tmp/work")
    monkeypatch.setattr(gateway, "fetch_pr_diff", lambda ctx: "diff")
    monkeypatch.setattr(gateway, "run_all_agents", lambda ctx: {})

    def fake_persist(ctx, results, all_issues, execution_ms, conn=None):
        captured["ms"] = execution_ms
        return 1

    monkeypatch.setattr(gateway, "_persist_to_db", fake_persist)

    gateway.process_pr(_ctx(), do_comment=False)

    assert "ms" in captured, "process_pr does not pass execution_ms to _persist_to_db"
    assert isinstance(captured["ms"], int) and captured["ms"] >= 0
