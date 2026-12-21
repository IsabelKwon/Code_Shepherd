"""Data contracts between Dev3 agents — Pydantic v2 models."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel


class RepoInfo(BaseModel):
    clone_url: str
    commit_sha: str
    language: str = "python"
    test_command: str = "pytest --cov=src --cov-report=json"


class Developer(BaseModel):
    id: str
    skill_level: str = "junior"
    tech_stack: list[str] = []


class Dev3Context(BaseModel):
    developer: Developer
    previous_pr_issues: list[dict] = []


class Dev3Input(BaseModel):
    task_id: str
    scan_id: int
    pr_id: str
    pr_diff: str
    repo: RepoInfo
    developer: Developer


class Issue(BaseModel):
    severity: Literal["Critical", "Major", "Minor"]
    file: str
    line: Optional[int] = None
    message: str
    rule_id: str
    suggestion: str = ""
    keyword: str = ""        # Main category (fixed Korean label, Dev4 GROUP BY statistics key) — §3.5
    sub_category: str = ""   # Standard detailed type label (fixed mapping only for detected items, empty otherwise) — Dev4
    code_context: str = ""   # One-line function description (LLM, performance issues only; empty without a key) — Dev4
    rag_context: str = ""    # Retrieved in-house guide (qualitative, for quoting in comments, optional) — RAG §6
    # ── scan_issues columns unified with Dev2 ──
    github_id: str = ""              # PR author's GitHub ID (string) — developer.id
    code_snippet: str = ""           # Full source of the problem function (AST = fact, performance issues only)
    programming_language: str = ""   # "python" etc. (detected from requirements)
    framework: str = ""              # django/flask/fastapi etc. (parsed from requirements)
    framework_version: str = ""      # Pinned framework version (only if present)


class SummaryCount(BaseModel):
    critical: int = 0
    major: int = 0
    minor: int = 0


class AgentOutput(BaseModel):
    task_id: str
    scan_id: int
    pr_id: str
    agent: Literal["test_verification", "performance"]
    issues: list[Issue] = []
    summary: SummaryCount = SummaryCount()
    metrics: Optional[dict] = None
    execution_ms: int = 0
