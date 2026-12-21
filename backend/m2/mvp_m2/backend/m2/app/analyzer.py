"""m2 static analysis and security scan — runs tools on a PR diff.

Contract: shared.contracts.IssueItem / IssueSummary / M2AnalyzeResponse.

The m2 service receives only a unified diff from the orchestrator (m1) (no work_dir).
So it restores the diff's post-image (added and context lines) to temporary files and then runs the tools.

If a tool (pylint / radon / bandit / semgrep / eslint) is not installed,
it is gracefully skipped with an empty result (root GLOBAL_AGENT_RULE / sub2 CLAUDE.md §12 —
a missing tool must not block the pipeline).
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Literal

from shared.contracts import IssueItem, IssueSummary

Agent = Literal["static_analysis", "security_scan"]

_TOOL_TIMEOUT = 30  # seconds
_SUPPORTED_EXT = {".py", ".js", ".jsx", ".ts", ".tsx"}

_LANG_BY_EXT = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
}

# Tool severity → contract severity mapping (same as the dev2 tool definitions)
_PYLINT_SEVERITY = {"E": "Critical", "F": "Critical", "W": "Major", "C": "Minor", "R": "Minor"}
_BANDIT_SEVERITY = {"HIGH": "Critical", "MEDIUM": "Major", "LOW": "Minor"}
_SEMGREP_SEVERITY = {"ERROR": "Critical", "WARNING": "Major", "INFO": "Minor"}
_ESLINT_SEVERITY = {2: "Critical", 1: "Major", 0: "Minor"}


# ── diff parsing ──────────────────────────────────────────────────────────────

def _parse_diff(pr_diff: str) -> dict[str, str]:
    """unified diff → {relpath: post-image content}.

    post-image = added ('+') lines + context (' ') lines. Deleted ('-') lines are excluded.
    Deleted files (`+++ /dev/null`) are skipped.
    """
    files: dict[str, list[str]] = {}
    current: list[str] | None = None

    for line in pr_diff.splitlines():
        if line.startswith("+++ "):
            path = line[4:].strip()
            if path.startswith("b/"):
                path = path[2:]
            current = None if (not path or path == "/dev/null") else files.setdefault(path, [])
            continue
        if line.startswith("--- ") or line.startswith("diff --git"):
            current = None
            continue
        if current is None:
            continue
        if line.startswith("@@") or line.startswith("\\"):
            continue
        if line.startswith("+"):
            current.append(line[1:])
        elif line.startswith(" "):
            current.append(line[1:])
        # Ignore deleted ('-') and other metadata lines

    return {rel: "\n".join(lines) + "\n" for rel, lines in files.items() if lines}


def _materialize(files: dict[str, str], root: str) -> list[str]:
    """Writes the restored files to a temporary directory → returns the list of written relative paths."""
    written: list[str] = []
    for rel, content in files.items():
        if Path(rel).suffix.lower() not in _SUPPORTED_EXT:
            continue
        abs_path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(abs_path) or root, exist_ok=True)
        Path(abs_path).write_text(content, encoding="utf-8")
        written.append(rel)
    return written


def _group_by_lang(paths: list[str]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for p in paths:
        lang = _LANG_BY_EXT.get(Path(p).suffix.lower(), "unknown")
        groups.setdefault(lang, []).append(p)
    return groups


# ── tool execution ────────────────────────────────────────────────────────────

def _run(cmd: list[str], cwd: str) -> str | None:
    """Runs a subprocess → returns stdout. None if the tool is missing or times out (graceful skip)."""
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, capture_output=True, text=True, timeout=_TOOL_TIMEOUT
        )
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return None
    return proc.stdout


def _relativize(path: str, root: str) -> str:
    if path and os.path.isabs(path):
        try:
            path = os.path.relpath(path, root)
        except ValueError:
            pass
    normalized = (path or "").replace(os.sep, "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def _resolve_semgrep() -> list[str] | None:
    """The runnable semgrep command. None in unsupported environments such as native Windows."""
    exe = shutil.which("semgrep")
    if exe:
        return [exe]
    if os.name == "nt":
        return None
    if importlib.util.find_spec("semgrep") is not None:
        return [sys.executable, "-m", "semgrep"]
    return None


def _run_pylint(paths: list[str], cwd: str) -> list[IssueItem]:
    out = _run([sys.executable, "-m", "pylint", "--output-format=json", "--score=no", *paths], cwd)
    if not out:
        return []
    try:
        raw = json.loads(out)
    except json.JSONDecodeError:
        return []
    return [
        IssueItem(
            severity=_PYLINT_SEVERITY.get(str(i.get("type", "W"))[:1].upper(), "Minor"),
            line=i.get("line"),
            file=i.get("path"),
            message=i.get("message", ""),
            rule_id=f"SA-{i.get('message-id', 'UNKNOWN')}",
            suggestion=f"pylint: {i.get('symbol', '')}",
        )
        for i in raw
    ]


def _run_radon(paths: list[str], cwd: str) -> list[IssueItem]:
    out = _run([sys.executable, "-m", "radon", "cc", "--json", "--min", "B", *paths], cwd)
    if not out:
        return []
    try:
        raw = json.loads(out)
    except json.JSONDecodeError:
        return []
    items: list[IssueItem] = []
    for filepath, funcs in raw.items():
        if not isinstance(funcs, list):
            continue
        for func in funcs:
            cc = func.get("complexity", 0)
            if cc > 10:
                items.append(
                    IssueItem(
                        severity="Major",
                        line=func.get("lineno"),
                        file=filepath,
                        message=f"순환복잡도 {cc} 감지 (함수: {func.get('name')})",
                        rule_id="SA-COMPLEXITY",
                        suggestion="함수를 더 작은 단위로 분리하세요.",
                    )
                )
    return items


def _run_eslint(paths: list[str], cwd: str) -> list[IssueItem]:
    out = _run(["eslint", "--format=json", *paths], cwd)
    if not out:
        return []
    try:
        raw = json.loads(out)
    except json.JSONDecodeError:
        return []
    items: list[IssueItem] = []
    for file_result in raw:
        rel = _relativize(file_result.get("filePath", ""), cwd)
        for msg in file_result.get("messages", []):
            items.append(
                IssueItem(
                    severity=_ESLINT_SEVERITY.get(msg.get("severity", 1), "Minor"),
                    line=msg.get("line"),
                    file=rel,
                    message=msg.get("message", ""),
                    rule_id=f"JS-{msg.get('ruleId') or 'UNKNOWN'}",
                    suggestion=f"eslint: {msg.get('ruleId') or ''}",
                )
            )
    return items


def _run_bandit(paths: list[str], cwd: str) -> list[IssueItem]:
    out = _run([sys.executable, "-m", "bandit", "-r", "-f", "json", *paths], cwd)
    if out is None:
        return []
    try:
        raw = json.loads(out or "{}")
    except json.JSONDecodeError:
        return []
    return [
        IssueItem(
            severity=_BANDIT_SEVERITY.get(i.get("issue_severity", "LOW"), "Minor"),
            line=i.get("line_number"),
            file=i.get("filename"),
            message=i.get("issue_text", ""),
            rule_id=f"SEC-{i.get('test_id', 'UNKNOWN')}",
            suggestion=i.get("more_info") or "Bandit 보안 가이드 참조",
        )
        for i in raw.get("results", [])
    ]


def _run_semgrep(paths: list[str], cwd: str) -> list[IssueItem]:
    cmd = _resolve_semgrep()
    if cmd is None:
        return []
    out = _run([*cmd, "--config=p/owasp-top-ten", "--json", *paths], cwd)
    if not out:
        return []
    try:
        raw = json.loads(out)
    except json.JSONDecodeError:
        return []
    return [
        IssueItem(
            severity=_SEMGREP_SEVERITY.get(
                i.get("extra", {}).get("severity", "WARNING"), "Major"
            ),
            line=i.get("start", {}).get("line"),
            file=i.get("path"),
            message=i.get("extra", {}).get("message", ""),
            rule_id=f"OWASP-{str(i.get('check_id', 'UNKNOWN')).split('.')[-1]}",
            suggestion=i.get("extra", {}).get("fix") or "Semgrep OWASP 가이드 참조",
        )
        for i in raw.get("results", [])
    ]


def _run_tools(rel_paths: list[str], cwd: str, agent: Agent) -> list[IssueItem]:
    issues: list[IssueItem] = []
    for lang, paths in _group_by_lang(rel_paths).items():
        if agent == "static_analysis":
            if lang == "python":
                issues += _run_pylint(paths, cwd)
                issues += _run_radon(paths, cwd)
            elif lang in ("javascript", "typescript"):
                issues += _run_eslint(paths, cwd)
        else:  # security_scan
            if lang == "python":
                issues += _run_bandit(paths, cwd)
                issues += _run_semgrep(paths, cwd)
            else:
                issues += _run_semgrep(paths, cwd)
    return issues


def _summarize(issues: list[IssueItem]) -> IssueSummary:
    summary = IssueSummary()
    for issue in issues:
        if issue.severity == "Critical":
            summary.critical += 1
        elif issue.severity == "Major":
            summary.major += 1
        else:
            summary.minor += 1
    return summary


# ── public entry point ────────────────────────────────────────────────────────

def analyze(pr_diff: str, agent: Agent) -> tuple[list[IssueItem], IssueSummary, int]:
    """Analyzes a PR diff and returns (issue list, summary, execution time in ms).

    Returns an empty result if the diff is empty or has no supported files.
    """
    start = time.monotonic()
    files = _parse_diff(pr_diff or "")
    if not files:
        return [], IssueSummary(), int((time.monotonic() - start) * 1000)

    tmp = tempfile.mkdtemp(prefix="m2-")
    try:
        written = _materialize(files, tmp)
        issues = _run_tools(written, tmp, agent)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    for issue in issues:
        issue.file = _relativize(issue.file or "", tmp)

    return issues, _summarize(issues), int((time.monotonic() - start) * 1000)
