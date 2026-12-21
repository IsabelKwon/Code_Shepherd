"""[Dev2 template] Adapter for the static analysis and security agent.

★ Usage:
   1. Copy this file to dev2_adapter.py
   2. Replace the TODO part in analyze() below with the real Dev2 analysis
   3. Add one line to server.py:  import agents.dev2_adapter
   → Done. It runs automatically with the others when a PR arrives.

Rules (just follow these):
   - the function takes a single ctx (PRContext)
   - it returns list[dict] (each dict in the standard Issue format below)
   - do not touch the gateway code
"""
from __future__ import annotations

from registry import PRContext, register


@register("security_scan")          # ← agent name (your choice)
def analyze(ctx: PRContext) -> list[dict]:
    """Analyzes the cloned repo the Dev2 way (static analysis, security) → returns an issue list.

    Available in ctx:
        ctx.work_dir       # local path of the cloned code (read files from here)
        ctx.repo_full_name # "owner/repo"
        ctx.pr_number      # PR number
        ctx.commit_sha     # commit SHA
        ctx.pr_diff        # unified diff of the PR (the part the new hire changed)
    """
    issues: list[dict] = []

    # ─────────────────────────────────────────────
    # TODO: replace with the real Dev2 analysis
    #   e.g. run ESLint/Pylint, detect SQL injection, OWASP checks etc.
    #   just read and analyze the files in ctx.work_dir
    #
    # Example) the shape that returns one security issue:
    #
    # issues.append({
    #     "severity": "Critical",          # "Critical" | "Major" | "Minor"
    #     "file": "src/auth.py",           # file path
    #     "line": 23,                      # line number (None if there is none)
    #     "message": "Possible SQL injection: user input is inserted directly into the query",
    #     "rule_id": "SEC-001",            # security=SEC-xxx, static analysis=SA-xxx
    #     "suggestion": "Use parameter binding",
    #     "_agent": "security_scan",       # this agent's name (same as @register above)
    # })
    # ─────────────────────────────────────────────

    return issues


# If you want static analysis as a separate agent from security, add one more function:
#
# @register("static_analysis")
# def analyze_static(ctx: PRContext) -> list[dict]:
#     ...
#     return issues
