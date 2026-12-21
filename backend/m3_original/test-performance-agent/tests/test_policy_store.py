"""Policy as Data — config/policy_store.py TDD.

Reads the numeric criteria from GCP convention_policies (jsonb). Returns an empty dict if the DB cannot be read
→ the caller uses the hardcoded fallback. Risk 3: numbers are read exactly as structured data (not by an LLM).
Every external dependency (DB) is isolated with monkeypatch.
"""
import pytest

from config import policy_store


@pytest.fixture(autouse=True)
def _reset_cache():
    policy_store.reset_cache()
    yield
    policy_store.reset_cache()


# ─── 1) no DB (POSTGRES_URL not set) → empty dict (leads to the fallback) ─────
def test_load_policies_empty_when_no_db(monkeypatch):
    monkeypatch.setattr(policy_store, "_connect", lambda: None)
    assert policy_store.load_policies() == {}
    assert policy_store.get_params("coverage") is None


# ─── 2) DB exception → empty dict (prevents hallucination/outages) ────────────
def test_load_policies_empty_on_exception(monkeypatch):
    def boom():
        raise RuntimeError("connection refused")
    monkeypatch.setattr(policy_store, "_connect", boom)
    assert policy_store.load_policies() == {}


# ─── 3) reads a policy in the DB unchanged (jsonb=dict) ───────────────────────
class _FakeCur:
    def __init__(self, rows):
        self._rows = rows
    def execute(self, *a):
        pass
    def fetchall(self):
        return self._rows
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False


class _FakeConn:
    def __init__(self, rows):
        self._rows = rows
        self.closed = False
    def cursor(self):
        return _FakeCur(self._rows)
    def close(self):
        self.closed = True


def test_load_policies_reads_db(monkeypatch):
    rows = [("coverage", {"default": 0.80, "payment": 0.90})]
    monkeypatch.setattr(policy_store, "_connect", lambda: _FakeConn(rows))
    params = policy_store.get_params("coverage")
    assert params == {"default": 0.80, "payment": 0.90}


# ─── 4) cache: the second call does not query the DB again ────────────────────
def test_load_policies_cached(monkeypatch):
    calls = {"n": 0}

    def connect():
        calls["n"] += 1
        return _FakeConn([("coverage", {"default": 0.75})])
    monkeypatch.setattr(policy_store, "_connect", connect)
    policy_store.load_policies()
    policy_store.load_policies()
    assert calls["n"] == 1  # Cache → connects only once


# ─── 5) upsert_policy: the INSERT/ON CONFLICT SQL is called ───────────────────
def test_upsert_policy_executes(monkeypatch):
    captured = {}

    class Cur:
        def execute(self, sql, params=None):
            captured["sql"] = sql
            captured["params"] = params
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    class Conn:
        def cursor(self):
            return Cur()

    policy_store.upsert_policy(Conn(), "coverage", "TEST-001",
                              {"default": 0.80})
    assert "convention_policies" in captured["sql"]
    assert "ON CONFLICT" in captured["sql"]
    assert captured["params"][0] == "coverage"
    assert captured["params"][1] == "TEST-001"
