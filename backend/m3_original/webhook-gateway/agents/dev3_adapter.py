"""Dev3 (test-performance-agent) adapter — registers the analysis function with the gateway.

★ Dev2 only needs to create its own adapter (dev2_adapter.py) modeled on this file.
   Rule: analyze(ctx) -> list[dict]  (each dict in the standard Issue format)
"""
from __future__ import annotations

import os
import sys

from registry import PRContext, register

# Add the test-performance-agent path
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_TP = os.path.join(_ROOT, "test-performance-agent")


@register("test_verification_and_performance")
def analyze(ctx: PRContext) -> list[dict]:
    """Analyzes the cloned repo with Dev3 → returns an issue list (dicts)."""
    # Isolated import of the Dev3 modules (prevents name clashes)
    saved = {m: sys.modules.pop(m, None)
             for m in ("contracts", "main", "config", "config.settings")}
    if _TP not in sys.path:
        sys.path.insert(0, _TP)
    try:
        from contracts import Dev3Input, Developer, RepoInfo
        import main as dev3_main

        # Measure coverage (Docker sandbox). The host may not be able to read the coverage.json
        # created by the container, so it takes the returned coverage dict and writes the file itself.
        try:
            import json as _json
            from prepare.sandbox import run_sandbox
            res = run_sandbox(ctx.work_dir)
            cov = res.get("coverage")
            if cov:
                cov_path = os.path.join(ctx.work_dir, "coverage.json")
                try:
                    if os.path.exists(cov_path):
                        os.remove(cov_path)          # Remove container leftovers
                except OSError:
                    pass
                with open(cov_path, "w", encoding="utf-8") as f:
                    _json.dump(cov, f)
                print(f"  [dev3] coverage measured: "
                      f"{cov.get('totals',{}).get('percent_covered',0):.1f}%")
            else:
                print("  [dev3] coverage could not be collected (some test_verification may be missed)")
        except Exception as e:  # noqa: BLE001
            print(f"  [dev3] coverage measurement skipped: {type(e).__name__}: {e}")

        # Use only the real PR diff (the key feature: only comment on what the new hire changed).
        # If the diff cannot be fetched, honestly return an empty result instead of making one up.
        if not ctx.pr_diff:
            print("  [dev3] no PR diff → cannot analyze (a fake diff is never made)")
            return []

        repo = RepoInfo(clone_url=ctx.clone_url, commit_sha=ctx.commit_sha)
        inp = Dev3Input(
            task_id=f"gw-{ctx.pr_number}", scan_id=ctx.pr_number,
            pr_id=str(ctx.pr_number), pr_diff=ctx.pr_diff,
            repo=repo,
            developer=Developer(id=ctx.author or "junior", skill_level="junior"),
        )
        outputs = dev3_main.run(inp, ctx.work_dir)

        issues: list[dict] = []
        for o in outputs:
            for i in o.issues:
                issues.append({
                    "severity": i.severity, "file": i.file, "line": i.line,
                    "message": i.message, "rule_id": i.rule_id,
                    "suggestion": i.suggestion, "_agent": o.agent,
                    "keyword": i.keyword, "sub_category": i.sub_category,
                    "code_context": i.code_context, "rag_context": i.rag_context,
                    # ── new columns unified with Dev2 (connected to the gateway INSERT after the GCP ALTER ADD) ──
                    "github_id": i.github_id, "code_snippet": i.code_snippet,
                    "programming_language": i.programming_language,
                    "framework": i.framework, "framework_version": i.framework_version,
                })
        return issues
    finally:
        # Clear the Dev3 module cache (prevents import clashes with other agents)
        for m in ("contracts", "main", "config", "config.settings"):
            sys.modules.pop(m, None)


# (The fake diff function was removed — only the real PR diff is used)
