"""Framework detection — Issue.programming_language, framework, framework_version (unified with Dev2).

Reads requirements.txt (pyproject.toml if missing) and parses the Python web framework and its pinned
version. File parsing = fact, so no LLM. Repo-level information → the same for every issue.

- Without a dependency file everything is empty (safe): programming_language is not filled either.
- With several frameworks, one is chosen by priority (django > fastapi > flask).
"""
from __future__ import annotations

import re
from pathlib import Path

# Priority order (first wins)
FRAMEWORKS = ["django", "fastapi", "flask"]

_REQ_FILES = ("requirements.txt", "pyproject.toml")


def _read_dependency_text(repo_path: str) -> str | None:
    """Content of requirements.txt (preferred) or pyproject.toml. None if neither exists."""
    repo = Path(repo_path)
    for name in _REQ_FILES:
        path = repo / name
        if path.exists():
            try:
                return path.read_text(encoding="utf-8")
            except OSError:
                return None
    return None


def _parse_framework(text: str) -> tuple[str, str]:
    """Extracts one framework name and version from the dependency text by priority. (framework, version)."""
    for fw in FRAMEWORKS:
        # Framework name at the start of a line (case-insensitive), optionally with '==version'
        m = re.search(
            rf"(?im)^\s*{re.escape(fw)}\s*(?:==\s*([0-9][\w.\-]*))?",
            text,
        )
        if m:
            return fw, (m.group(1) or "")
    return "", ""


def detect(repo_path: str) -> tuple[str, str, str]:
    """(programming_language, framework, framework_version). All empty without a dependency file."""
    text = _read_dependency_text(repo_path)
    if text is None:
        return "", "", ""
    framework, version = _parse_framework(text)
    return "python", framework, version


def augment_issues(issues: list, repo_path: str) -> None:
    """Fills programming_language, framework and framework_version on every issue (modified in place)."""
    language, framework, version = detect(repo_path)
    if not language:
        return
    for issue in issues:
        issue.programming_language = language
        issue.framework = framework
        issue.framework_version = version
