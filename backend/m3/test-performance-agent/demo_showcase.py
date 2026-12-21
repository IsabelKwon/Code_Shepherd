"""Showcase that measures the whole pipeline for real (steps 1–6 and 8). Each step: ① what ② where ③ actual value.

Step 7 (Gemini comment) belongs to the pr-comment-agent package, so it is split into demo_comment.py.
Step 8 is insert→SELECT→rollback (0 changes to the shared DB). To be deleted after running.
"""
import json
import os
import shutil
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load_google_key():
    env = HERE / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("GOOGLE_API_KEY="):
                v = line.split("=", 1)[1].strip().strip('"').strip("'")
                if v:
                    os.environ["GOOGLE_API_KEY"] = v
                    return True
    return False


def banner(n, title):
    print("\n" + "=" * 64)
    print(f"[Step {n}] {title}")
    print("=" * 64)


def main():
    has_key = _load_google_key()
    os.environ["RAG_ENABLED"] = "1"
    os.environ.setdefault("HF_HUB_OFFLINE", "1")  # Use the cached model (prevents download stalls)

    from contracts import Developer, Dev3Input, RepoInfo
    import main as dev3_main
    from prepare.sandbox import run_sandbox
    import persist
    import psycopg2

    # ── step 1: clone (my PC) ─────────────────────────────────────────────
    banner(1, "코드 클론")
    print("① Bring the newcomer's PR code to analyze into the work folder")
    print("② Where: my PC (production uses GitHub git clone, the demo copies a bundled sample)")
    src_fixture = HERE / "tests" / "fixtures" / "sample_repo"
    work = Path(tempfile.mkdtemp(prefix="showcase_"))
    shutil.copytree(src_fixture, work / "repo")
    work_dir = str(work / "repo")
    py_files = [str(p.relative_to(work_dir)) for p in Path(work_dir).rglob("*.py")]
    print(f"③ Actual: {work_dir}")
    print(f"   .py files received: {py_files}")

    # ── step 2: Docker pytest coverage ───────────────────────────────────
    banner(2, "Docker 컨테이너에서 pytest + 커버리지 실측")
    print("① Really run the tests of the newcomer's code inside an isolated Docker container → measure coverage")
    print("② Where: Docker container (image dev3-sandbox)")
    sb = run_sandbox(work_dir)
    cov = sb.get("coverage") or {}
    pct = cov.get("totals", {}).get("percent_covered")
    print(f"③ Actual: returncode={sb['returncode']} (Docker exit code)")
    if pct is not None:
        print(f"   ★ Line coverage = {pct:.1f}%  ← the real number measured by the Docker container")
        print(f"   Measured files: {list(cov.get('files', {}).keys())}")
    else:
        print("   coverage could not be collected")

    # ── steps 3–6: Dev3 analysis (main.run in one go) ────────────────────
    diff = (HERE / "tests" / "fixtures" / "sample_pr.diff").read_text(encoding="utf-8")
    inp = Dev3Input(task_id="showcase", scan_id=999, pr_id="PR-showcase",
                    pr_diff=diff, repo=RepoInfo(clone_url="", commit_sha=""),
                    developer=Developer(id="junior_dev_01"))
    print("\n(running main.run — 6 detectors + code_context(Gemini) + RAG(pgvector)…)")
    outputs = dev3_main.run(inp, work_dir)
    issues = [i for o in outputs for i in o.issues]

    banner(3, "탐지기 6개 — 결함 탐지 (AST=사실)")
    print("① Detect N+1, complexity, coverage, missing tests etc. in the newcomer's code")
    print("② Where: my PC (Python AST analysis)")
    print(f"③ Actual: {len(issues)} detected")
    for i in issues:
        loc = f"{i.file}:{i.line}" if i.line else i.file
        print(f"   - [{i.rule_id}] {loc}  {i.message[:48]}")

    banner(4, "5컬럼 정규화 (Dev4 통계용)")
    print("① Classify each issue by keyword, sub_category etc. so statistics are easy")
    print("② Where: my PC (fixed mapping, not an LLM)")
    print("③ Actual:")
    for i in issues:
        print(f"   - {i.rule_id}: keyword='{i.keyword}' / sub_category='{i.sub_category}'")

    banner(5, "code_context — 함수 한 줄 설명 (LLM)")
    print(f"① The LLM explains the function an issue points to in one line  (GOOGLE_API_KEY loaded={has_key})")
    print("② Where: Gemini (Google) — free key")
    print("③ Actual:")
    for i in issues:
        if i.code_context:
            print(f"   - {i.file}:{i.line} → \"{i.code_context}\"")
    if not any(i.code_context for i in issues):
        print("   (code_context empty — no key, or the function was not found)")

    banner(6, "⭐ RAG — 사내 컨벤션 검색 (pgvector)")
    print("① Semantic search of internal guides with the issue message, filling rag_context")
    print("② Where: GCP pgvector (BGE-M3 embedding runs on my PC)")
    print("③ Actual:")
    for i in issues:
        if i.rag_context:
            print(f"   - [{i.rule_id}] {i.file}:{i.line}")
            print(f"       Matched internal guide: {i.rag_context[:90].replace(chr(10),' ')}…")
    if not any(i.rag_context for i in issues):
        print("   (rag_context empty — RAG_ENABLED is off or there were no search results)")

    # Save the issues for the comment (step 7)
    payload = [{
        "severity": i.severity, "file": i.file, "line": i.line,
        "message": i.message, "rule_id": i.rule_id, "suggestion": i.suggestion,
        "_agent": o.agent, "keyword": i.keyword,
        "sub_category": i.sub_category,
        "code_context": i.code_context, "rag_context": i.rag_context,
    } for o in outputs for i in o.issues]
    (HERE / "showcase_issues.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n({len(payload)} issues for step 7 → saved to showcase_issues.json)")

    # ── step 8: load to GCP → SELECT → rollback ──────────────────────────
    banner(8, "GCP 적재 (삽입 → SELECT 확인 → 롤백)")
    print("① Load the analysis results into scan_issues in the shared DB (Dev4 reads them by scan_id)")
    print("② Where: GCP PostgreSQL")
    conn = psycopg2.connect(persist._pg_url(), connect_timeout=15)
    try:
        with conn.cursor() as cur:
            cur.execute("INSERT INTO scan_executions (task_id, pr_id, user_id) "
                        "SELECT %s,%s,user_id FROM users LIMIT 1 RETURNING id",
                        ("showcase-task", "PR-showcase"))
            scan_id = cur.fetchone()[0]
            for i in issues:
                ag = "performance" if i.rule_id.startswith("PERF") else "test_verification"
                # rag_context is for the comment (step 7) — not a DB statistics column → load only 5 columns
                cur.execute(
                    "INSERT INTO scan_issues (scan_id,agent,severity,rule_id,file,line,"
                    "message,suggestion,keyword,sub_category,"
                    "code_context) VALUES "
                    "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (scan_id, ag, i.severity, i.rule_id, i.file, i.line, i.message,
                     i.suggestion, i.keyword,
                     i.sub_category, i.code_context))
            cur.execute("SELECT rule_id, keyword, sub_category, left(code_context,28) "
                        "FROM scan_issues WHERE scan_id=%s ORDER BY id", (scan_id,))
            rows = cur.fetchall()
        print(f"③ Actual: loaded into scan_id={scan_id}, {len(rows)} rows (read back with SELECT):")
        print("   (rag_context is for comments, so it is not stored in the DB — only 5 columns are loaded)")
        for r in rows:
            print(f"   - {r[0]} | keyword={r[1]} | sub_category={r[2]} | "
                  f"code_context~'{r[3]}…'")
        conn.rollback()
        print("   → rolled back (nothing is really left in the shared DB)")
    finally:
        conn.close()

    # Clean up the working folder
    shutil.rmtree(work, ignore_errors=True)
    print("\n[Steps 1-6 and 8 done] For the step 7 comment: py demo_comment.py (pr-comment-agent)")


if __name__ == "__main__":
    main()
