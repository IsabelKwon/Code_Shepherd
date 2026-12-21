"""B2 — rag/store.py TDD (convention_embeddings DDL + ensure function).

Addresses risk 2 (tight schema coupling): keeps the table and dimension in one module.
Isolated without a real DB: injects a fake conn/cursor and checks only the executed SQL.
"""
from rag import store


class _FakeCursor:
    def __init__(self, log: list):
        self.log = log

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        self.log.append(sql)


class _FakeConn:
    def __init__(self):
        self.log: list = []

    def cursor(self):
        return _FakeCursor(self.log)


# ─── 1) the extension + table DDL runs ────────────────────────────────────────
def test_ensure_executes_extension_and_table():
    conn = _FakeConn()
    store.ensure_convention_table(conn)
    sql = "\n".join(conn.log)
    assert "CREATE EXTENSION IF NOT EXISTS vector" in sql
    assert "convention_embeddings" in sql


# ─── 2) the dimension matches the setting (1024) ──────────────────────────────
def test_ddl_uses_configured_dimension():
    from config import settings
    assert f"vector({settings.EMBED_DIM})" in store.CONVENTION_DDL
    assert "vector(1024)" in store.CONVENTION_DDL  # BGE-M3


# ─── 3) idempotent (IF NOT EXISTS), so safe to re-run ─────────────────────────
def test_ddl_is_idempotent():
    assert "CREATE TABLE IF NOT EXISTS convention_embeddings" in store.CONVENTION_DDL
