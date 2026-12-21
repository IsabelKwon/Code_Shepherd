"""Policy (numeric evaluation criteria) store — reads from GCP convention_policies, with a fallback on failure.

Policy as Data: "criteria" such as coverage thresholds and exemption rules live in the DB (jsonb), not in code.
When the policy owner edits only the in-house documents (→ loaded by rag.load_conventions), the criteria take effect.

Principles:
- Risk 3: numbers are structured jsonb data read **exactly by code** (no natural-language parsing by an LLM).
- Safeguard: if the DB cannot be read (no POSTGRES_URL/no table/exception), returns an empty dict
  → the caller (config/conventions.py etc.) falls back to the hardcoded defaults.
- Cache: queried only once per run (so detectors do not hit the DB for every file).
- Measurement and verdict logic stays in the callers (coverage.py etc.). This only "supplies the criteria".
"""
from __future__ import annotations

import json

import persist

CONVENTION_POLICIES_DDL = """
CREATE TABLE IF NOT EXISTS convention_policies (
    policy_key text PRIMARY KEY,
    rule_id    text,
    params     jsonb NOT NULL,
    updated_at timestamptz DEFAULT now()
);
"""

# Per-run cache — {policy_key: params(dict)}. None = not read yet.
_CACHE: dict | None = None


def ensure_table(conn) -> None:
    """Creates convention_policies if it does not exist (IF NOT EXISTS, safe)."""
    with conn.cursor() as cur:
        cur.execute(CONVENTION_POLICIES_DDL)


def _connect():
    """GCP Postgres connection (POSTGRES_URL). None if missing. Monkeypatched in tests."""
    url = persist._pg_url()
    if not url:
        return None
    import psycopg2  # noqa: PLC0415

    return psycopg2.connect(url, connect_timeout=10)


def load_policies(force: bool = False) -> dict:
    """Reads all of convention_policies as {policy_key: params} and caches it.

    DB not configured/no table/exception → empty dict (safe), so the caller falls back.
    """
    global _CACHE
    if _CACHE is not None and not force:
        return _CACHE

    policies: dict = {}
    conn = None
    try:
        conn = _connect()
        if conn is not None:
            with conn.cursor() as cur:
                cur.execute("SELECT policy_key, params FROM convention_policies")
                for key, params in cur.fetchall():
                    if isinstance(params, dict):  # jsonb → dict (psycopg2)
                        policies[key] = params
    except Exception:
        policies = {}  # No table/connection failure → leads to the fallback (never uses made-up criteria)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    _CACHE = policies
    return policies


def get_params(policy_key: str) -> dict | None:
    """params (dict) of one policy. None if not in the DB → caller falls back."""
    return load_policies().get(policy_key)


def reset_cache() -> None:
    """Clears the cache (for tests and refreshing after a reload)."""
    global _CACHE
    _CACHE = None


def upsert_policy(conn, policy_key: str, rule_id: str, params: dict) -> None:
    """UPSERTs one policy (updates it if it exists). params is stored as jsonb."""
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO convention_policies (policy_key, rule_id, params, updated_at)
               VALUES (%s, %s, %s::jsonb, now())
               ON CONFLICT (policy_key) DO UPDATE SET
                 rule_id = excluded.rule_id,
                 params  = excluded.params,
                 updated_at = now()""",
            (policy_key, rule_id, json.dumps(params)),
        )
