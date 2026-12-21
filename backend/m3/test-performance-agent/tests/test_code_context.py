"""Dev4 request — Issue.code_context (one-line function description) TDD tests.

Flow: extract the source of the function an issue points to (AST = fact) → the LLM describes it in one line (judgment) →
fill issue.code_context. The output contract (AgentOutput) does not change; only an optional field is filled.

- Dormant without GOOGLE_API_KEY: code_context stays an empty string.
- Several issues in the same function call the LLM only once (cache).
- Tests inject (mock) describe or monkeypatch _has_llm_key.
"""
import textwrap
from pathlib import Path

import pytest

from contracts import (AgentOutput, Developer, Dev3Input, Issue, RepoInfo,
                       SummaryCount)

SAMPLE_REPO = Path(__file__).parent / "fixtures" / "sample_repo"


def _write(tmp_path, code: str) -> str:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "f.py").write_text(textwrap.dedent(code), encoding="utf-8")
    return str(tmp_path)


# ─── 0) model default ─────────────────────────────────────────────────────────
def test_issue_code_context_default_empty():
    """Issue.code_context is an empty string by default (compatible with existing calls)."""
    i = Issue(severity="Minor", file="x.py", message="m", rule_id="R")
    assert i.code_context == ""


# ─── 1) without a key, describe_function returns an empty string (safe) ───────
def test_describe_function_empty_without_key(monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    from enrich.code_context import describe_function
    assert describe_function("def f(): pass") == ""


# ─── 2) without a key, augment is inactive (issues unchanged) ─────────────────
def test_augment_dormant_without_key(tmp_path, monkeypatch):
    from enrich import code_context
    monkeypatch.setattr(code_context, "_has_llm_key", lambda: False)
    repo = _write(tmp_path, """
        def load_cart_items(uid):
            return db.query(uid)
    """)
    issue = Issue(severity="Minor", file="src/f.py", line=2,
                  message="m", rule_id="PERF-002")
    code_context.augment_issues([issue], repo,
                                describe=lambda s: "호출되면 안 됨")
    assert issue.code_context == ""


# ─── 3) with a key, fills code_context with the function description ──────────
def test_augment_sets_code_context(tmp_path, monkeypatch):
    from enrich import code_context
    monkeypatch.setattr(code_context, "_has_llm_key", lambda: True)
    repo = _write(tmp_path, """
        def load_cart_items(uid):
            for x in items:
                db.query(x)
    """)
    issue = Issue(severity="Major", file="src/f.py", line=3,
                  message="N+1", rule_id="PERF-002")
    code_context.augment_issues(
        [issue], repo, describe=lambda s: "장바구니 항목 불러오는 함수")
    assert issue.code_context == "장바구니 항목 불러오는 함수"


# ─── 4) skips line=None issues (overall coverage) ─────────────────────────────
def test_augment_skips_issue_without_line(tmp_path, monkeypatch):
    from enrich import code_context
    monkeypatch.setattr(code_context, "_has_llm_key", lambda: True)
    repo = _write(tmp_path, "def f(): pass\n")
    issue = Issue(severity="Major", file="(전체)", line=None,
                  message="cov", rule_id="TEST-001")
    code_context.augment_issues([issue], repo, describe=lambda s: "X")
    assert issue.code_context == ""


# ─── 5) two issues in the same function → the LLM is called once (cache) ──────
def test_augment_caches_same_function(tmp_path, monkeypatch):
    from enrich import code_context
    monkeypatch.setattr(code_context, "_has_llm_key", lambda: True)
    repo = _write(tmp_path, """
        def busy(items):
            for x in items:
                db.query(x)
            for a in items:
                for b in items:
                    pass
    """)
    calls = {"n": 0}

    def fake(src):
        calls["n"] += 1
        return "바쁜 함수"

    i1 = Issue(severity="Major", file="src/f.py", line=3,
               message="N+1", rule_id="PERF-002")
    i2 = Issue(severity="Minor", file="src/f.py", line=6,
               message="O(n^2)", rule_id="PERF-001")
    code_context.augment_issues([i1, i2], repo, describe=fake)
    assert i1.code_context == "바쁜 함수"
    assert i2.code_context == "바쁜 함수"
    assert calls["n"] == 1  # Same function → only once


# ─── 6) module-level line (outside a function) → not found → empty string ─────
def test_augment_module_level_line_no_function(tmp_path, monkeypatch):
    from enrich import code_context
    monkeypatch.setattr(code_context, "_has_llm_key", lambda: True)
    repo = _write(tmp_path, "X = 1\nY = 2\n")
    issue = Issue(severity="Minor", file="src/f.py", line=1,
                  message="m", rule_id="PERF-001")
    code_context.augment_issues([issue], repo, describe=lambda s: "X")
    assert issue.code_context == ""


# ─── 7) connected through to the end of main.run() (mock describe) ────────────
def test_main_run_populates_code_context(monkeypatch):
    from enrich import code_context
    from main import run
    monkeypatch.setattr(code_context, "_has_llm_key", lambda: True)
    monkeypatch.setattr(code_context, "describe_function", lambda s: "설명됨")

    diff = (SAMPLE_REPO.parent / "sample_pr.diff").read_text(encoding="utf-8")
    inp = Dev3Input(
        task_id="t", scan_id=1, pr_id="P", pr_diff=diff,
        repo=RepoInfo(clone_url="", commit_sha=""), developer=Developer(id="d"),
    )
    outputs = run(inp, str(SAMPLE_REPO))
    all_issues = [i for o in outputs for i in o.issues]
    enriched = [i for i in all_issues if i.code_context == "설명됨"]
    assert enriched, "an issue inside a function must have code_context filled"


# ─── 7b) code_snippet: full function source (AST = fact, filled without a key) ─
def test_code_snippet_filled_without_key(tmp_path, monkeypatch):
    from enrich import code_context
    monkeypatch.setattr(code_context, "_has_llm_key", lambda: False)
    repo = _write(tmp_path, """
        def load_cart_items(uid):
            for x in items:
                db.query(x)
    """)
    issue = Issue(severity="Major", file="src/f.py", line=3,
                  message="N+1", rule_id="PERF-002")
    code_context.augment_issues([issue], repo, describe=lambda s: "안 불림")
    # The full function source is in code_snippet unchanged (no LLM key needed)
    assert "def load_cart_items(uid):" in issue.code_snippet
    assert "db.query(x)" in issue.code_snippet
    # The LLM description (code_context) is empty without a key
    assert issue.code_context == ""


# ─── 7c) main.run: code_context and code_snippet only on performance (PERF) issues ─
def test_main_run_enriches_perf_only(monkeypatch):
    from enrich import code_context
    from main import run
    monkeypatch.setattr(code_context, "_has_llm_key", lambda: True)
    monkeypatch.setattr(code_context, "describe_function", lambda s: "설명됨")

    diff = (SAMPLE_REPO.parent / "sample_pr.diff").read_text(encoding="utf-8")
    inp = Dev3Input(
        task_id="t", scan_id=1, pr_id="P", pr_diff=diff,
        repo=RepoInfo(clone_url="", commit_sha=""), developer=Developer(id="d"),
    )
    outputs = run(inp, str(SAMPLE_REPO))

    # test_verification issues are never filled (performance only)
    for o in outputs:
        if o.agent == "test_verification":
            for i in o.issues:
                assert i.code_context == ""
                assert i.code_snippet == ""

    # Performance issues inside a function have both filled
    perf_issues = [i for o in outputs if o.agent == "performance" for i in o.issues]
    assert any(i.code_snippet for i in perf_issues), "a PERF function issue needs code_snippet"
    assert any(i.code_context == "설명됨" for i in perf_issues), "a PERF function issue needs code_context"


# ─── 8) local SQLite persist round trip ───────────────────────────────────────
def test_persist_sqlite_roundtrips_code_context(tmp_path):
    import sqlite3

    import persist as p

    issue = Issue(
        severity="Major", file="src/cart.py", line=8, message="N+1",
        rule_id="PERF-002", code_context="장바구니 항목 불러오는 함수",
    )
    out = AgentOutput(
        task_id="t", scan_id=3, pr_id="P", agent="performance",
        issues=[issue], summary=SummaryCount(major=1),
    )
    db = str(tmp_path / "d.db")
    orig = p.DB_PATH
    p.DB_PATH = db
    try:
        p.persist(3, [out])
    finally:
        p.DB_PATH = orig

    conn = sqlite3.connect(db)
    conn.executescript(p.SCHEMA)
    row = conn.execute(
        "SELECT code_context FROM scan_issues WHERE scan_id=3"
    ).fetchone()
    conn.close()
    assert row == ("장바구니 항목 불러오는 함수",)
