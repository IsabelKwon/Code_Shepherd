"""Dev3 pipeline — orchestration of the golden 4 detectors.

run(dev3_input, repo_path) → list[AgentOutput]

Detection order:
  1. coverage.measure()          (runs first for test_verification)
  2. missing_funcs.detect()      (depends on coverage.json)
  3. nplus1.detect()             (can run in parallel)
  4. complexity.detect()         (can run in parallel)

Partial failure allowed: if a detector raises an exception, its result is replaced with an empty one (PRD §3 principle ②).
"""
from __future__ import annotations

import os
import time

from assemble.output import assemble_output
from contracts import AgentOutput, Dev3Input
from enrich import code_context, framework
from filter.diff_filter import filter_issues, parse_diff
from harness import instrument
from performance import complexity, nplus1
from rag import augment as rag_augment
from test_verification import coverage, missing_funcs


@instrument("dev3.run", "chain")
def run(dev3_input: Dev3Input, repo_path: str) -> list[AgentOutput]:
    """Runs the golden 4 detectors, applies the diff filter → returns 2 AgentOutputs."""
    t0 = time.time()

    changed = parse_diff(dev3_input.pr_diff)

    # ── test_verification detectors ───────────────
    try:
        cov_issues, metrics = coverage.measure(repo_path, changed)
    except Exception:
        cov_issues, metrics = [], None

    try:
        mf_issues = missing_funcs.detect(repo_path, changed)
    except Exception:
        mf_issues = []

    # ── performance detectors ────────────────────
    try:
        n1_issues = nplus1.detect(repo_path, changed)
    except Exception:
        n1_issues = []

    try:
        cx_issues = complexity.detect(repo_path, changed)
    except Exception:
        cx_issues = []

    elapsed_ms = int((time.time() - t0) * 1000)

    # ── diff intersection filter ─────────────────
    test_issues = filter_issues(cov_issues + mf_issues, changed, repo_path)
    perf_issues = filter_issues(n1_issues + cx_issues, changed, repo_path)

    # ── fill code_snippet (AST) and code_context (LLM) — performance (PERF) issues only (requested by Dev4) ──
    # Not filled for test issues: Dev4 uses the function source/description only in performance analysis.
    code_context.augment_issues(perf_issues, repo_path)

    # ── fill programming_language, framework, framework_version (repo level, all issues) ──
    framework.augment_issues(test_issues + perf_issues, repo_path)

    # ── fill github_id — PR author's GitHub ID (string), all issues ──
    github_id = dev3_input.developer.id
    for issue in test_issues + perf_issues:
        issue.github_id = github_id

    # ── fill in-house convention RAG (rag_context) — only when RAG_ENABLED (disabled by default) ──
    # Off by default: so BGE-M3 loading and GCP access do not happen normally or in tests.
    if os.getenv("RAG_ENABLED"):
        rag_augment.augment_issues(test_issues)
        rag_augment.augment_issues(perf_issues)

    # ── assembly ────────────────────────────────
    tv_output = assemble_output(
        task_id=dev3_input.task_id,
        scan_id=dev3_input.scan_id,
        pr_id=dev3_input.pr_id,
        agent="test_verification",
        issues=test_issues,
        metrics=metrics,
        execution_ms=elapsed_ms,
    )
    perf_output = assemble_output(
        task_id=dev3_input.task_id,
        scan_id=dev3_input.scan_id,
        pr_id=dev3_input.pr_id,
        agent="performance",
        issues=perf_issues,
        metrics=None,
        execution_ms=elapsed_ms,
    )

    return [tv_output, perf_output]


# ─────────────────────────────────────────────────────────────────────────────
# __main__: runs with the fixture input and saves demo_output.json
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import json
    from pathlib import Path

    from contracts import Developer, RepoInfo

    repo_path = str(Path("tests/fixtures/sample_repo").resolve())
    pr_diff = Path("tests/fixtures/sample_pr.diff").read_text(encoding="utf-8")

    inp = Dev3Input(
        task_id="demo-task-001",
        scan_id=1,
        pr_id="PR-demo",
        pr_diff=pr_diff,
        repo=RepoInfo(clone_url="https://github.com/example/repo", commit_sha="abc123"),
        developer=Developer(id="junior_dev_01"),
    )

    outputs = run(inp, repo_path)

    total_issues = sum(len(o.issues) for o in outputs)
    print(f"Issues detected: {total_issues}")
    for o in outputs:
        print(f"  [{o.agent}] major={o.summary.major} minor={o.summary.minor}")
        for i in o.issues:
            loc = f"{i.file}:{i.line}" if i.line else i.file
            print(f"    [{i.severity}] {i.rule_id}  {loc}  {i.message[:50]}")

    output_data = [o.model_dump() for o in outputs]
    Path("demo_output.json").write_text(
        json.dumps(output_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\ndemo_output.json saved")
