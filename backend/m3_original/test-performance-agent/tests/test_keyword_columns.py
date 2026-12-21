"""Dev4 request §3.5 — Issue keyword column TDD tests.

- keyword : main category (fixed Korean label, GROUP BY statistics key)

(sub_keyword and metric_value were removed from the code when the columns were unified with Dev2 — no longer checked.)
Checks that each detector fills keyword according to the §3.5 table.
"""
import textwrap
from pathlib import Path

from contracts import Issue

SAMPLE_REPO = Path(__file__).parent / "fixtures" / "sample_repo"


# ─── helpers ──────────────────────────────────────────────────────────────────
def _write(tmp_path, code: str) -> tuple[str, dict]:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "f.py").write_text(textwrap.dedent(code), encoding="utf-8")
    return str(tmp_path), {"src/f.py": set(range(1, 100))}


# ─── 0) model default ─────────────────────────────────────────────────────────
def test_issue_keyword_default_empty():
    """Issue.keyword is an empty string by default (compatible with existing calls)."""
    i = Issue(severity="Minor", file="x.py", message="m", rule_id="R")
    assert i.keyword == ""


# ─── 1) TEST-001 coverage ─────────────────────────────────────────────────────
def test_coverage_keyword_fields():
    """TEST-001 → keyword='커버리지 미충족' (coverage not met)."""
    from test_verification.coverage import measure
    issues, _ = measure(str(SAMPLE_REPO))
    assert len(issues) == 1
    assert issues[0].keyword == "커버리지 미충족"


# ─── 2) TEST-004 missing tests ────────────────────────────────────────────────
def test_missing_funcs_keyword_fields():
    """TEST-004 → keyword='테스트 누락' (missing tests)."""
    from test_verification.missing_funcs import detect
    issues = detect(str(SAMPLE_REPO), {"src/posts.py": set(range(1, 100))})
    assert issues, "at least one TEST-004 issue must be found"
    for i in issues:
        assert i.keyword == "테스트 누락"


# ─── 3) PERF-002 N+1 ──────────────────────────────────────────────────────────
def test_nplus1_keyword_fields(tmp_path):
    """PERF-002 → keyword='N+1 쿼리' (N+1 query)."""
    from performance.nplus1 import detect
    repo, changed = _write(tmp_path, """
        for item in items:
            db.query(item)
    """)
    issues = detect(repo, changed)
    assert len(issues) == 1
    assert issues[0].keyword == "N+1 쿼리"


# ─── 4) PERF-001 complexity ───────────────────────────────────────────────────
def test_complexity_keyword_fields(tmp_path):
    """PERF-001 → keyword='시간복잡도' (time complexity)."""
    from performance.complexity import detect
    repo, changed = _write(tmp_path, """
        for x in xs:
            for y in ys:
                z = x + y
    """)
    issues = detect(repo, changed)
    assert len(issues) == 1
    assert issues[0].keyword == "시간복잡도"


# ─── 5) TEST-003 edge cases (heuristic) ───────────────────────────────────────
def test_edge_cases_keyword_fields(tmp_path, monkeypatch):
    """TEST-003 → keyword='엣지케이스 누락' (missing edge cases)."""
    from test_verification import edge_cases
    monkeypatch.setattr(edge_cases, "_has_llm_key", lambda: False)
    repo, changed = _write(tmp_path, """
        def calc_price(price, rate):
            return price * (1 - rate)
    """)
    issues = edge_cases.detect(repo, changed)
    assert len(issues) == 1
    assert issues[0].keyword == "엣지케이스 누락"


# ─── 6) PERF-003 memory leak (heuristic) ──────────────────────────────────────
def test_memory_leak_keyword_fields(tmp_path, monkeypatch):
    """PERF-003 → keyword='메모리 누수' (memory leak)."""
    from performance import memory_leak
    monkeypatch.setattr(memory_leak, "_has_llm_key", lambda: False)
    repo, changed = _write(tmp_path, """
        EVENTS = []

        def log_event(evt):
            EVENTS.append(evt)
    """)
    issues = memory_leak.detect(repo, changed)
    assert len(issues) == 1
    assert issues[0].keyword == "메모리 누수"


# ─── 7) local SQLite persist round trip (keyword) ─────────────────────────────
def test_persist_sqlite_roundtrips_keyword_column(tmp_path):
    """persist() → saves keyword to scan_issues and restores it."""
    import sqlite3

    import persist as p
    from contracts import AgentOutput, SummaryCount

    issue = Issue(
        severity="Major", file="(전체)", line=None, message="커버리지 낮음",
        rule_id="TEST-001", keyword="커버리지 미충족",
    )
    out = AgentOutput(
        task_id="t", scan_id=1, pr_id="P", agent="test_verification",
        issues=[issue], summary=SummaryCount(major=1),
    )

    db = str(tmp_path / "d.db")
    orig = p.DB_PATH
    p.DB_PATH = db
    try:
        p.persist(1, [out])
    finally:
        p.DB_PATH = orig

    conn = sqlite3.connect(db)
    conn.executescript(p.SCHEMA)
    row = conn.execute(
        "SELECT keyword FROM scan_issues WHERE scan_id=1"
    ).fetchone()
    conn.close()
    assert row == ("커버리지 미충족",)
