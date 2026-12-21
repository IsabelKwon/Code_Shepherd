"""Gateway core — takes the PR info, clones the repo and calls every registered agent.

Flow:
  PRContext(repo·sha·pr_number)
    → git clone (get the code)
    → collect the diff through the GitHub API
    → call every registered analysis agent (partial failure allowed)
    → merge issues + aggregate + comment + post to GitHub
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
import urllib.request

from registry import PRContext, registered_agents


def clone_repo(ctx: PRContext) -> str:
    """Shallow-clones the repo and checks out the PR branch/commit → returns the local path.

    The PR's defective code is only on the feature branch, so commit_sha or branch must be
    given (the default clone gets only main and gives an empty result).
    """
    work = tempfile.mkdtemp(prefix="gw_repo_")
    # Clone the PR branch directly (if possible) — gets the branch with the defective code
    if ctx.branch:
        r = subprocess.run(
            ["git", "clone", "--depth", "1", "--branch", ctx.branch,
             ctx.clone_url, work],
            capture_output=True,
        )
        if r.returncode == 0:
            return work
    # fallback: default clone, then check out commit_sha
    subprocess.run(
        ["git", "clone", "--depth", "1", ctx.clone_url, work],
        check=True, capture_output=True,
    )
    if ctx.commit_sha:
        subprocess.run(
            ["git", "-C", work, "fetch", "--depth", "1", "origin", ctx.commit_sha],
            check=True, capture_output=True,
        )
        subprocess.run(
            ["git", "-C", work, "checkout", ctx.commit_sha],
            check=True, capture_output=True,
        )
    return work


def fetch_pr_diff(ctx: PRContext, token: str = "") -> str:
    """Fetches the PR's unified diff through the GitHub API (empty string without a token)."""
    token = token or os.getenv("GITHUB_TOKEN", "")
    url = f"https://api.github.com/repos/{ctx.repo_full_name}/pulls/{ctx.pr_number}"
    req = urllib.request.Request(url)
    req.add_header("Accept", "application/vnd.github.v3.diff")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception:
        return ""


def run_all_agents(ctx: PRContext) -> dict[str, list[dict]]:
    """Calls every registered analysis agent. Returns the results as {agent_name: issues[]}.

    Partial failure allowed: if one agent dies, the rest continue.
    """
    results: dict[str, list[dict]] = {}
    for agent in registered_agents():
        try:
            issues = agent.fn(ctx) or []
        except Exception as e:  # noqa: BLE001
            print(f"  [partial_fail] {agent.name}: {e}")
            issues = []
        results[agent.name] = issues
    return results


def process_pr(ctx: PRContext, *, do_comment: bool = True) -> dict:
    """Processes one whole PR: clone → diff → analysis → (aggregation, comment).

    Returns:
        {"context": ctx, "results": {...}, "verdict": str, "comment": str, "post": {...}}
    """
    # 1. clone + diff
    ctx.work_dir = clone_repo(ctx)
    if not ctx.pr_diff:
        ctx.pr_diff = fetch_pr_diff(ctx)

    # 2. Call every registered agent (measures the analysis time)
    t0 = time.perf_counter()
    results = run_all_agents(ctx)
    execution_ms = int((time.perf_counter() - t0) * 1000)
    all_issues = [i for issues in results.values() for i in issues]

    out: dict = {
        "context": ctx,
        "results": results,
        "issue_count": len(all_issues),
    }

    # 3. Load to the DB (Dev4 reads it by scan_id) — scan_executions + scan_issues + scan_summaries
    try:
        scan_id = _persist_to_db(ctx, results, all_issues, execution_ms)
        out["scan_id"] = scan_id
        print(f"  [DB] scan_id={scan_id} loaded (Dev4 can read it)")
    except Exception as e:  # noqa: BLE001
        print(f"  [DB load skipped] {type(e).__name__}: {e}")

    # 4. (Optional) aggregation and comment — connects pr-comment-agent
    if do_comment:
        try:
            verdict, comment, post = _aggregate_and_comment(ctx, all_issues)
            out.update(verdict=verdict, comment=comment, post=post)
        except Exception as e:  # noqa: BLE001
            print(f"  [comment skipped] {e}")

    return out


def _pg_url() -> str:
    """Looks for POSTGRES_URL in env or the sibling .env."""
    if os.getenv("POSTGRES_URL"):
        return os.environ["POSTGRES_URL"]
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for d in ("test-performance-agent", "pr-comment-agent", "webhook-gateway"):
        p = os.path.join(root, d, ".env")
        if os.path.exists(p):
            for ln in open(p, encoding="utf-8"):
                ln = ln.strip()
                if ln.startswith("POSTGRES_URL="):
                    return ln.split("=", 1)[1].strip()
    raise RuntimeError("POSTGRES_URL missing")


def _persist_to_db(ctx: PRContext, results: dict, all_issues: list[dict],
                   execution_ms: int = 0, conn=None) -> int:
    """Loads to the shared DB. Creates 1 scan_executions row → scan_issues INSERT + scan_summaries UPSERT.

    user_id is picked automatically: any 1 user from the users table through a subquery (no PII in code/logs).
    execution_ms = total analysis time (ms). When conn is injected, the caller controls commit and close (test isolation).
    """
    own = conn is None
    if own:
        import json as _json
        import psycopg2
        from psycopg2.extras import Json

        conn = psycopg2.connect(_pg_url(), connect_timeout=10)
    try:
        with conn.cursor() as cur:
            # (The team already created the scan_summaries table — no CREATE, only INSERT)
            # 1 scan_executions row (user_id is 1 demo user, picked automatically)
            cur.execute("""
                INSERT INTO scan_executions (task_id, pr_id, user_id, execution_ms)
                SELECT %s, %s, user_id, %s FROM users LIMIT 1
                RETURNING id
            """, (f"gw-{ctx.pr_number}", str(ctx.pr_number), execution_ms))
            row = cur.fetchone()
            if not row:
                raise RuntimeError("cannot create scan_executions because the users table is empty")
            scan_id = row[0]

            # Group by agent and load
            for agent_name, issues in results.items():
                if not issues:
                    continue
                # Normalize the agent value (CHECK constraint: test_verification/performance/...)
                for i in issues:
                    ag = _normalize_agent(i.get("_agent") or agent_name)
                    cur.execute("""
                        INSERT INTO scan_issues
                          (scan_id, agent, severity, rule_id, file, line, message, suggestion,
                           keyword, sub_keyword, metric_value, sub_category, code_context)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    """, (scan_id, ag, i["severity"], i.get("rule_id", ""),
                          i.get("file", ""), i.get("line"), i.get("message", ""),
                          i.get("suggestion", ""),
                          i.get("keyword", ""), i.get("sub_keyword", ""),
                          i.get("metric_value", ""), i.get("sub_category", ""),
                          i.get("code_context", "")))
                # Aggregate + metrics
                grp: dict = {}
                for i in issues:
                    ag = _normalize_agent(i.get("_agent") or agent_name)
                    g = grp.setdefault(ag, {"critical": 0, "major": 0, "minor": 0})
                    g[i["severity"].lower()] += 1
                for ag, c in grp.items():
                    cur.execute("""
                        INSERT INTO scan_summaries (scan_id, agent, critical, major, minor, metrics)
                        VALUES (%s,%s,%s,%s,%s,%s)
                        ON CONFLICT (scan_id, agent) DO UPDATE SET
                          critical=excluded.critical, major=excluded.major,
                          minor=excluded.minor, metrics=excluded.metrics
                    """, (scan_id, ag, c["critical"], c["major"], c["minor"], None))
        if own:
            conn.commit()
        return scan_id
    finally:
        if own:
            conn.close()


def _normalize_agent(name: str) -> str:
    """Normalizes to a value allowed by the scan_issues.agent CHECK."""
    allowed = {"static_analysis", "security_scan", "test_verification", "performance"}
    if name in allowed:
        return name
    # The Dev3 adapter puts 'test_verification'/'performance' in _agent. Anything else defaults to performance
    return name if name in allowed else "performance"


def _aggregate_and_comment(ctx: PRContext, issues: list[dict]):
    """Calls aggregation, comment and posting in pr-comment-agent (lazy import)."""
    import sys
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    prc = os.path.join(root, "pr-comment-agent")
    sys.path.insert(0, prc)

    # Load GITHUB_TOKEN and GOOGLE_API_KEY from pr-comment-agent/.env (shared by the gateway)
    prc_env = os.path.join(prc, ".env")
    if os.path.exists(prc_env):
        for ln in open(prc_env, encoding="utf-8"):
            ln = ln.strip()
            if ln and not ln.startswith("#") and "=" in ln:
                k, v = ln.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())

    from contracts import CombinedIssue  # type: ignore
    from llm_refiner import refine
    from github_poster import post_comment

    combined = [
        CombinedIssue(
            severity=i["severity"], file=i.get("file", ""), line=i.get("line"),
            message=i.get("message", ""), rule_id=i.get("rule_id", ""),
            suggestion=i.get("suggestion", ""), source_agent=i.get("_agent", ""),
            rag_context=i.get("rag_context", ""),  # In-house guide citation — RAG §6
        )
        for i in issues
    ]
    crit = sum(1 for i in combined if i.severity == "Critical")
    major = sum(1 for i in combined if i.severity == "Major")
    verdict = "escalate" if crit >= 1 else ("rework" if major >= 3 else "lgtm")

    comment = refine(combined, verdict, "junior")
    owner, name = ctx.repo_full_name.split("/", 1)
    post = post_comment("", comment, owner=owner, repo=name, pr_num=ctx.pr_number)
    return verdict, comment, post
