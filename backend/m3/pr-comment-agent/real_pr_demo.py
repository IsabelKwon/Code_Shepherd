"""Live demo on the real GitHub PR #1 — analysis → generate/post the comment.

Flow:
  1. clone the real repo (prepare_repo)
  2. measure pytest --cov in the Docker sandbox → create coverage.json (fallback without Docker)
  3. detect with Dev3 run() (N+1, O(n²), missing tests, coverage)
  4. pr-comment-agent: aggregate → refine → post_comment
  5. really post to PR #1 with a GITHUB_TOKEN, dry run without one

Settings: GITHUB_TOKEN and GITHUB_REPO in pr-comment-agent/.env
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TP = os.path.join(ROOT, "test-performance-agent")

# Load .env
_envp = os.path.join(HERE, ".env")
if os.path.exists(_envp):
    for line in open(_envp, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

REPO_URL = "https://github.com/kskt1234-netizen/-dev3-demo.git"
COMMIT_SHA = "d66400e667094a25788217a236f0daade4390955"
PR_NUM = 1


def banner(t):
    print(f"\n{'=' * 64}\n  {t}\n{'=' * 64}")


def main():
    banner("실제 GitHub PR #1 라이브 데모")

    # ── 1. clone ──
    sys.path.insert(0, TP)
    from contracts import Dev3Input, Developer, RepoInfo
    from prepare.repo import prepare_repo

    print("\n[1] Clone the repo")
    repo = RepoInfo(clone_url=REPO_URL, commit_sha=COMMIT_SHA)
    work = prepare_repo(repo)
    print(f"    → {work}")

    # Use all lines of the file added by the new hire (posts.py) as the diff (to pass the filter)
    posts = os.path.join(work, "src", "posts.py")
    nlines = len(open(posts, encoding="utf-8").read().splitlines()) if os.path.exists(posts) else 25
    pr_diff = (
        "diff --git a/src/posts.py b/src/posts.py\n"
        "--- /dev/null\n+++ b/src/posts.py\n"
        f"@@ -0,0 +1,{nlines} @@\n" + "\n".join("+x" for _ in range(nlines))
    )

    # ── 2. measure coverage in the Docker sandbox ──
    print("\n[2] Docker sandbox: measure with pytest --cov")
    try:
        from prepare.sandbox import run_sandbox
        res = run_sandbox(work)
        cov = res.get("coverage")
        if cov:
            pct = cov.get("totals", {}).get("percent_covered", 0)
            print(f"    → measured coverage: {pct:.1f}%")
        else:
            print("    ⚠ coverage could not be collected → continuing without it")
    except Exception as e:
        print(f"    ⚠ Docker failed ({type(e).__name__}) → static analysis only")

    # ── 3. Dev3 detection ──
    print("\n[3] Dev3 detection (detectors)")
    import main as dev3_main
    inp = Dev3Input(
        task_id="real-demo-001", scan_id=1, pr_id=str(PR_NUM),
        pr_diff=pr_diff, repo=repo,
        developer=Developer(id="junior_dev_01", skill_level="junior"),
    )
    outputs = dev3_main.run(inp, work)
    n = sum(len(o.issues) for o in outputs)
    print(f"    → {n} issues detected")
    for o in outputs:
        for i in o.issues:
            loc = f"{i.file}:{i.line}" if i.line else i.file
            print(f"       [{i.severity:6}] {i.rule_id:10} {loc}")

    # ── 4. aggregation and comment (pr-comment-agent) ──
    print("\n[4] Aggregate, judge, comment (pr-comment-agent)")
    # Both folders have modules with the same names (contracts/main), so imports clash → clear the Dev3 module cache, then
    # put the pr-comment path first
    for m in ("contracts", "main", "config", "config.settings"):
        sys.modules.pop(m, None)
    if TP in sys.path:
        sys.path.remove(TP)
    sys.path.insert(0, HERE)
    from aggregator import aggregate
    from llm_refiner import refine
    from github_poster import post_comment

    combined, verdict, summary = aggregate(outputs)
    print(f"    → aggregate: C{summary.critical}/M{summary.major}/m{summary.minor}, verdict={verdict}")
    comment = refine(combined, verdict, "junior")
    print(f"    → comment generated ({len(comment)} chars)")

    # ── 5. post to GitHub ──
    print("\n[5] Post to GitHub PR #1")
    repo_full = os.getenv("GITHUB_REPO", "kskt1234-netizen/-dev3-demo")
    owner, name = repo_full.split("/", 1)
    result = post_comment("", comment, owner=owner, repo=name, pr_num=PR_NUM)
    if result["mode"] == "github":
        print(f"    ✅ Really posted! comment_id={result['comment_id']}")
        print(f"    → https://github.com/{repo_full}/pull/{PR_NUM}")
    elif result["mode"] == "dry_run":
        print(f"    📄 dry-run (no token) → {result['path']}")
        print("    → add GITHUB_TOKEN to .env to really post it")

    banner("생성된 코멘트")
    print("\n" + comment)


if __name__ == "__main__":
    main()
