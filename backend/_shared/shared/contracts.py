"""Pydantic DTOs for inter-service requests/responses (single source of truth for contracts — SSoT).

Input/output contracts the orchestrator (m1) uses when calling each module.
Module teams implement their endpoints to match the DTOs in this file.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Common
# ---------------------------------------------------------------------------

class IssueItem(BaseModel):
    severity: Literal["Critical", "Major", "Minor"]
    line: int | None = None
    file: str | None = None
    message: str
    rule_id: str | None = None
    suggestion: str | None = None


class IssueSummary(BaseModel):
    critical: int = 0
    major: int = 0
    minor: int = 0


# ---------------------------------------------------------------------------
# m0 — KMS ingest
# ---------------------------------------------------------------------------

class M0IngestRequest(BaseModel):
    task_id: str = Field(..., description="UUID — 트리거 단위 추적 키")
    source: Literal["upload", "notion", "confluence", "slack"] = "upload"
    doc_id: str = Field(..., description="처리할 문서 ID")
    trace_id: str | None = None


class M0IngestResponse(BaseModel):
    task_id: str
    status: Literal["accepted", "processing", "done", "failed"] = "accepted"
    message: str = "Stub — not implemented"


# ---------------------------------------------------------------------------
# m2 — static analysis and security scan
# ---------------------------------------------------------------------------

class AnalysisContext(BaseModel):
    architecture_docs: list[str] = Field(default_factory=list)
    coding_conventions: str = ""
    previous_pr_issues: list[str] = Field(default_factory=list)


class DeveloperProfile(BaseModel):
    id: str
    skill_level: Literal["junior", "mid", "senior"] = "junior"
    tech_stack: list[str] = Field(default_factory=list)


class M2AnalyzeRequest(BaseModel):
    task_id: str
    pr_id: str
    pr_diff: str
    context: AnalysisContext = Field(default_factory=AnalysisContext)
    developer: DeveloperProfile | None = None
    trace_id: str | None = None


class M2AnalyzeResponse(BaseModel):
    task_id: str
    agent: Literal["static_analysis", "security_scan"]
    issues: list[IssueItem] = Field(default_factory=list)
    summary: IssueSummary = Field(default_factory=IssueSummary)
    execution_ms: int = 0


# ---------------------------------------------------------------------------
# m3 — test verification and performance analysis
# ---------------------------------------------------------------------------

class M3VerifyRequest(BaseModel):
    task_id: str
    pr_id: str
    pr_diff: str
    # Optional: needed for real analysis (clone→run). If absent, return empty issues (never fabricate).
    # Backward compatible — fine if m1 does not send it yet (None).
    clone_url: str | None = None
    commit_sha: str | None = None
    context: AnalysisContext = Field(default_factory=AnalysisContext)
    developer: DeveloperProfile | None = None
    trace_id: str | None = None


class M3VerifyResponse(BaseModel):
    task_id: str
    agent: Literal["test_verification", "performance"]
    issues: list[IssueItem] = Field(default_factory=list)
    summary: IssueSummary = Field(default_factory=IssueSummary)
    execution_ms: int = 0


class M3ReviewRequest(BaseModel):
    """Collect the results of the 4 modules and request verdict, comment and publishing (same shape as M4EvaluateRequest + repository/pr_number)."""
    task_id: str
    pr_id: str
    repository: str  # "owner/repo" — where the comment is posted
    pr_number: int
    static_analysis: M2AnalyzeResponse | None = None
    security_scan: M2AnalyzeResponse | None = None
    test_verification: M3VerifyResponse | None = None
    performance: M3VerifyResponse | None = None
    developer: DeveloperProfile | None = None
    trace_id: str | None = None


class M3ReviewResponse(BaseModel):
    task_id: str
    pr_id: str
    verdict: Literal["lgtm", "rework", "escalate"] = "lgtm"
    comment_posted: bool = False
    comment_url: str | None = None
    persisted: bool = False


# ---------------------------------------------------------------------------
# m4 — curriculum and verdict
# ---------------------------------------------------------------------------

class M4EvaluateRequest(BaseModel):
    task_id: str
    pr_id: str
    static_analysis: M2AnalyzeResponse | None = None
    security_scan: M2AnalyzeResponse | None = None
    test_verification: M3VerifyResponse | None = None
    performance: M3VerifyResponse | None = None
    developer: DeveloperProfile | None = None
    trace_id: str | None = None


class M4EvaluateResponse(BaseModel):
    task_id: str
    pr_id: str
    verdict: Literal["lgtm", "rework", "escalate"] = "lgtm"
    comment_body: str = "Stub — not implemented"
    execution_ms: int = 0


class M4CurriculumRequest(BaseModel):
    task_id: str
    developer: DeveloperProfile
    trace_id: str | None = None


class M4CurriculumResponse(BaseModel):
    task_id: str
    developer_id: str
    roadmap: list[str] = Field(default_factory=list)
    message: str = "Stub — not implemented"


# ---------------------------------------------------------------------------
# m5 — GraphDB + YouTube (independent module)
# ---------------------------------------------------------------------------

class M5ExtractRequest(BaseModel):
    task_id: str = Field(..., description="UUID — 트리거 단위 추적 키")
    doc_id: str = Field(..., description="그래프 노드 연결 키 (필수)")
    source: Literal["upload", "manual"] = "upload"
    trace_id: str | None = None


class M5ExtractResponse(BaseModel):
    task_id: str
    doc_id: str
    status: Literal["accepted", "processing", "done", "failed"] = "accepted"
    entity_count: int = 0
    relationship_count: int = 0
    message: str = "Stub — not implemented"


class YoutubeVideoItem(BaseModel):
    title: str
    url: str
    video_id: str | None = None


class M5YoutubeRecommendRequest(BaseModel):
    task_id: str
    keywords: list[str] = Field(default_factory=list)
    doc_id: str | None = None
    trace_id: str | None = None


class M5YoutubeRecommendResponse(BaseModel):
    task_id: str
    videos: list[YoutubeVideoItem] = Field(default_factory=list)
    message: str = "Stub — not implemented"


# ---------------------------------------------------------------------------
# Trigger common
# ---------------------------------------------------------------------------

class PRTriggerPayload(BaseModel):
    """GitHub Webhook payload (simplified — only the fields m1 routing needs)."""
    action: str
    pr_id: str | None = None
    pr_diff: str = ""
    sender_login: str | None = None
    repository: str | None = None
    trace_id: str | None = None


class DocumentTriggerPayload(BaseModel):
    """Document upload completion signal."""
    doc_id: str
    source: Literal["upload", "notion", "confluence", "slack"] = "upload"
    trace_id: str | None = None
