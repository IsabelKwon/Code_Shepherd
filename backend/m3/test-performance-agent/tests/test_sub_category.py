"""Dev4 request — Issue.sub_category (standard detailed type label) TDD tests.

sub_category: fixed labels only for what we really detect (1:1 with rule_id, no LLM).
  - PERF-001 complexity   → "Nested Loop"
  - PERF-002 N+1      → "Database/API Loop Call"
  - TEST-003 edge cases → "null·빈값 미처리"
  - TEST-001 coverage  → "라인·브랜치"

The 8 we do not catch are not created (backlog). The other 2 we detect also get labels:
  - PERF-003 memory leak → "Unbounded Collection Growth"
  - TEST-004 missing tests → "Untested Public Function"
"""
import textwrap
from pathlib import Path

from contracts import Issue

SAMPLE_REPO = Path(__file__).parent / "fixtures" / "sample_repo"


def _write(tmp_path, code: str) -> tuple[str, dict]:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "f.py").write_text(textwrap.dedent(code), encoding="utf-8")
    return str(tmp_path), {"src/f.py": set(range(1, 100))}


# ─── 0) model default ─────────────────────────────────────────────────────────
def test_issue_sub_category_default_empty():
    """Issue.sub_category is an empty string by default (compatible with existing calls)."""
    i = Issue(severity="Minor", file="x.py", message="m", rule_id="R")
    assert i.sub_category == ""


# ─── 1) PERF-001 complexity → Nested Loop ─────────────────────────────────────
def test_complexity_sub_category(tmp_path):
    from performance.complexity import detect
    repo, changed = _write(tmp_path, """
        for x in xs:
            for y in ys:
                z = x + y
    """)
    issues = detect(repo, changed)
    assert len(issues) == 1
    assert issues[0].sub_category == "Nested Loop"


# ─── 2) PERF-002 N+1 → Database/API Loop Call ─────────────────────────────────
def test_nplus1_sub_category(tmp_path):
    from performance.nplus1 import detect
    repo, changed = _write(tmp_path, """
        for item in items:
            db.query(item)
    """)
    issues = detect(repo, changed)
    assert len(issues) == 1
    assert issues[0].sub_category == "Database/API Loop Call"


# ─── 3) TEST-003 edge cases → null·빈값 미처리 ─────────────────────────────────
def test_edge_cases_sub_category(tmp_path, monkeypatch):
    from test_verification import edge_cases
    monkeypatch.setattr(edge_cases, "_has_llm_key", lambda: False)
    repo, changed = _write(tmp_path, """
        def calc_price(price, rate):
            return price * (1 - rate)
    """)
    issues = edge_cases.detect(repo, changed)
    assert len(issues) == 1
    assert issues[0].sub_category == "null·빈값 미처리"


# ─── 4) TEST-001 coverage → 라인·브랜치 ────────────────────────────────────────
def test_coverage_sub_category():
    from test_verification.coverage import measure
    issues, _ = measure(str(SAMPLE_REPO))
    assert len(issues) == 1
    assert issues[0].sub_category == "라인·브랜치"


# ─── 5) PERF-003 memory leak → Unbounded Collection Growth ────────────────────
def test_memory_leak_sub_category(tmp_path, monkeypatch):
    from performance import memory_leak
    monkeypatch.setattr(memory_leak, "_has_llm_key", lambda: False)
    repo, changed = _write(tmp_path, """
        EVENTS = []

        def log_event(evt):
            EVENTS.append(evt)
    """)
    issues = memory_leak.detect(repo, changed)
    assert len(issues) == 1
    assert issues[0].sub_category == "Unbounded Collection Growth"


# ─── 6) TEST-004 missing tests → Untested Public Function ─────────────────────
def test_missing_funcs_sub_category():
    from test_verification.missing_funcs import detect
    issues = detect(str(SAMPLE_REPO), {"src/posts.py": set(range(1, 100))})
    assert issues, "at least one TEST-004 issue must be found"
    for i in issues:
        assert i.sub_category == "Untested Public Function"


# ─── 7) local SQLite persist round trip ───────────────────────────────────────
def test_persist_sqlite_roundtrips_sub_category(tmp_path):
    """persist() → saves sub_category to scan_issues and restores it."""
    import sqlite3

    import persist as p
    from contracts import AgentOutput, SummaryCount

    issue = Issue(
        severity="Major", file="src/cart.py", line=8, message="N+1",
        rule_id="PERF-002", keyword="N+1 쿼리",
        sub_category="Database/API Loop Call",
    )
    out = AgentOutput(
        task_id="t", scan_id=2, pr_id="P", agent="performance",
        issues=[issue], summary=SummaryCount(major=1),
    )

    db = str(tmp_path / "d.db")
    orig = p.DB_PATH
    p.DB_PATH = db
    try:
        p.persist(2, [out])
    finally:
        p.DB_PATH = orig

    conn = sqlite3.connect(db)
    conn.executescript(p.SCHEMA)
    row = conn.execute(
        "SELECT sub_category FROM scan_issues WHERE scan_id=2"
    ).fetchone()
    conn.close()
    assert row == ("Database/API Loop Call",)
