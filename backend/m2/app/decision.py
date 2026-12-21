"""m2 mini-orchestrator — analysis routing decision.

Looks at the PR diff and decides which analyses to run:
  - static analysis only / security scan only / both / skip

Basis for the decision (limited to what the tools can currently do):
  - The analyzer can only scan .py/.js/.jsx/.ts/.tsx files.
    → If there is no supported source file, there is nothing to analyze, so skip.
  - The static analysis and security scan tools run on the same set of source files.
    → By default, both are candidates when there are supported sources.
  - If there are security-sensitive signals (keywords/dependency file changes), the security scan is turned on explicitly.
    (Without supported sources, security signals alone still skip, because the tools have no files to scan.)
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from app.analyzer import _SUPPORTED_EXT, _parse_diff

# Security-sensitive keywords — if found in added code (diff post-image), prioritize the security scan.
# Case-insensitive. Kept to tokens to reduce false positives.
_SECURITY_KEYWORDS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "private_key",
    "credential",
    "eval(",
    "exec(",
    "subprocess",
    "os.system",
    "pickle",
    "yaml.load",
    "md5",
    "sha1",
    "select ",
    "insert ",
    "delete ",
    "drop ",
)

# Dependency/config files relevant to security (used as a signal even if the static/security tools cannot scan them directly)
_DEPENDENCY_FILES = (
    "requirements.txt",
    "pyproject.toml",
    "package.json",
    "package-lock.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "poetry.lock",
    "dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
)


class AnalysisDecision(BaseModel):
    """Orchestrator routing decision."""

    needs_static: bool = False
    needs_security: bool = False
    skip: bool = False
    reason: str = ""
    supported_files: list[str] = Field(default_factory=list)
    security_signal: bool = False


def _is_dependency_file(rel_path: str) -> bool:
    name = Path(rel_path).name.lower()
    return name in _DEPENDENCY_FILES


def _has_security_keyword(content: str) -> bool:
    lowered = content.lower()
    return any(kw in lowered for kw in _SECURITY_KEYWORDS)


def decide(pr_diff: str) -> AnalysisDecision:
    """PR diff → analysis routing decision."""
    files = _parse_diff(pr_diff or "")
    if not files:
        return AnalysisDecision(skip=True, reason="diff에서 복원된 파일 없음")

    supported = [
        rel for rel in files if Path(rel).suffix.lower() in _SUPPORTED_EXT
    ]
    security_signal = any(_is_dependency_file(rel) for rel in files) or any(
        _has_security_keyword(content) for content in files.values()
    )

    if not supported:
        # No scannable source files → skip because the tools have nothing to run on.
        reason = "지원 소스 파일(.py/.js/.ts) 변경 없음"
        if security_signal:
            reason += " (보안 신호는 있으나 스캔 대상 파일 없음)"
        return AnalysisDecision(skip=True, reason=reason, security_signal=security_signal)

    return AnalysisDecision(
        needs_static=True,
        needs_security=True,
        skip=False,
        reason="지원 소스 변경 감지",
        supported_files=supported,
        security_signal=security_signal,
    )
