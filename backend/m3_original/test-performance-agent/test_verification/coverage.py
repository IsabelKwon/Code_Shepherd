"""Test coverage analysis — parses coverage.json + computes 3 metrics + TEST-001 issues.

Returns: (list[Issue], dict | None)
- no coverage.json or num_statements=0 → ([], None)  ← honesty principle
- without branch data, the coverage_branch key itself is left out (no null)
- func coverage: AST body-line check — avoids the def-line trap
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Optional

from config.conventions import coverage_rules, threshold_for
from contracts import Issue
from harness import instrument


@instrument("coverage")
def measure(
    repo_path: str, changed: Optional[dict[str, set[int]]] = None
) -> tuple[list[Issue], Optional[dict]]:
    """Reads coverage.json, computes the metrics and creates issues.

    If changed (lines per changed file) is given, only modules stricter than the default (80%) (payment/auth etc.)
    are additionally judged per file against in-house criteria (risk 3: quantitative rules are structured in conventions).
    Without changed, the existing whole-aggregate behavior stays the same (backward compatible).
    """
    cov_path = Path(repo_path) / "coverage.json"
    if not cov_path.exists():
        return [], None

    data = json.loads(cov_path.read_text(encoding="utf-8"))
    totals = data.get("totals", {})
    num_statements = totals.get("num_statements", 0)

    if num_statements == 0:
        return [], None

    metrics: dict = {}
    issues: list[Issue] = []

    # Source of truth for criteria: DB (convention_policies) → hardcoded fallback if missing. Queried once per run.
    rules = coverage_rules()
    cov_default = rules["default"]

    # Line coverage
    line_pct = totals.get("percent_covered", 0.0) / 100.0
    metrics["coverage_line"] = round(line_pct, 4)

    if line_pct < cov_default:
        issues.append(
            Issue(
                severity="Major",
                file="(전체)",
                line=None,
                message=(
                    f"테스트 라인 커버리지 {line_pct * 100:.1f}%"
                    f" < 기준 {cov_default * 100:.0f}%."
                ),
                rule_id="TEST-001",
                suggestion="테스트를 추가해 커버리지를 80% 이상으로 올리세요.",
                keyword="커버리지 미충족",
                sub_category="라인·브랜치",
            )
        )

    # Branch coverage — add the key only when there is data (leave the key out otherwise)
    meta = data.get("meta", {})
    if meta.get("branch_coverage", False):
        num_branches = totals.get("num_branches", 0)
        if num_branches > 0:
            covered_branches = totals.get("covered_branches", 0)
            metrics["coverage_branch"] = round(covered_branches / num_branches, 4)

    # Function coverage — AST body-line check (avoids the def-line trap)
    func_cov = _calc_func_coverage(repo_path, data)
    if func_cov is not None:
        metrics["coverage_func"] = round(func_cov, 4)

    # ── In-house criteria per module (risk 3: quantitative rules are structured in conventions) ──
    # Among the changed files, only modules stricter than the default (payment/auth etc.) are judged per file.
    if changed:
        default_thr = cov_default
        norm_files = {k.replace("\\", "/"): v for k, v in data.get("files", {}).items()}
        for rel_path in changed:
            norm = rel_path.replace("\\", "/")
            fdata = norm_files.get(norm)
            if not fdata:
                continue
            fsummary = fdata.get("summary", {})
            if fsummary.get("num_statements", 0) == 0:
                continue
            thr = threshold_for(norm)
            if thr <= default_thr:
                continue  # Modules at or below the default are covered by the whole aggregate (avoids duplicates)
            file_pct = fsummary.get("percent_covered", 0.0) / 100.0
            if file_pct < thr:
                issues.append(
                    Issue(
                        severity="Major",
                        file=norm,
                        line=None,
                        message=(
                            f"테스트 라인 커버리지 {file_pct * 100:.1f}%"
                            f" < 사내 기준 {thr * 100:.0f}% ({norm})."
                        ),
                        rule_id="TEST-001",
                        suggestion=(
                            f"이 모듈은 사내 기준 {thr * 100:.0f}% 이상이 필요합니다."
                            " 테스트를 추가하세요."
                        ),
                        keyword="커버리지 미충족",
                        sub_category="라인·브랜치",
                    )
                )

    return issues, metrics


def _calc_func_coverage(repo_path: str, cov_data: dict) -> Optional[float]:
    """Computes body coverage per function using the AST.

    The def line always runs when the module is imported, so it is excluded and
    the decision uses the intersection of the body[0].lineno ~ end_lineno range and executed_lines.
    """
    total_funcs = 0
    covered_funcs = 0

    for rel_path_str, file_data in cov_data.get("files", {}).items():
        executed_lines = set(file_data.get("executed_lines", []))
        # Normalize Windows / Unix paths
        norm_rel = rel_path_str.replace("\\", "/")
        src_path = Path(repo_path) / Path(norm_rel)
        if not src_path.exists():
            continue

        try:
            source = src_path.read_text(encoding="utf-8")
            tree = ast.parse(source)
        except (SyntaxError, OSError):
            continue

        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not node.body:
                continue

            total_funcs += 1
            body_start = node.body[0].lineno
            body_end = node.end_lineno or body_start
            body_lines = set(range(body_start, body_end + 1))

            if body_lines & executed_lines:
                covered_funcs += 1

    if total_funcs == 0:
        return None
    return covered_funcs / total_funcs
