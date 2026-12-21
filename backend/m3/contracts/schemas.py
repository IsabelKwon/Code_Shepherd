"""Contract schemas — Dev3 code review agent (gate 2: do not modify after approval).

This file is the single source of truth for the whole pipeline.
- External input/output (ReviewInput/ReviewOutput) is 1:1 with the interface agreed by the team (brief §1.2).
- ReviewState is the LangGraph State. The input/output fields per node are 1:1 with the table in brief §3.
- Verifiability principle: Finding.rule_quote must string-match a corpus chunk, and evidence_lines
  must string-match the diff (checked automatically by the eval harness — hallucination rate metric).

Change process: submit a [decision request] → explicit approval by the owner → bump SCHEMA_VERSION and edit.
"""
from __future__ import annotations

from typing import Literal, TypedDict

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.0.0"  # Frozen — gate 2 approved (by the owner, D1 2026-06-12). Changes require a decision request + explicit approval.

Severity = Literal["Major", "Minor", "Info"]
Verdict = Literal["violation", "no_violation"]
Route = Literal["proceed", "requery", "gap_report"]


# ── External input/output (shared team interface contract, brief §1.2 — unchanged during the MVP) ──

class ReviewInput(BaseModel):
    """Pipeline input. Adapters (webhook/streamlit/harness) build and pass this shape."""
    diff: str                                  # Full unified diff
    file_paths: list[str]                      # List of relative paths of changed files
    repo_meta: dict = Field(default_factory=dict)
    # Recommended repo_meta keys (not enforced): repo, pr_number, head_sha, title, author


class ReviewOutput(BaseModel):
    """Final pipeline output. Adapters use it to POST the comment / show it on screen."""
    findings: list["Finding"]
    comment_md: str                            # Markdown with source citations (rule_id, §, file link)
    gap_report: "GapReport | None" = None      # Filled only for a guideline gap


# ── Internal data units ──────────────────────────────────────────────────

class Concept(BaseModel):
    """Output unit of ① extract_concepts."""
    name: str                                  # e.g. "외부 API 호출" (external API call)
    synonyms: list[str]                        # 3 by default (SYNONYMS_PER_CONCEPT in src/config.py)


class Chunk(BaseModel):
    """Output unit of ② retrieve — a corpus chunk per § section."""
    rule_id: str                               # e.g. "CONV-API-001"
    section: str                               # e.g. "§2"
    text: str                                  # Original chunk text (basis for rule_quote verification)
    severity: Severity
    score: float                               # Similarity (higher = more relevant)
    source_path: str                           # e.g. "corpus/external_api.md" — for source links in comments


class Finding(BaseModel):
    """Output unit of ④ judge — the verdict on one rule."""
    rule_id: str
    verdict: Verdict
    severity: Severity                         # severity of the cited rule, unchanged
    rule_quote: str                            # Quote from the corpus original — must be a partial match of the Chunk.text
    file: str                                  # Relative path of the violating file ("" allowed: when the file cannot be identified)
    evidence_lines: list[str]                  # Code lines copied exactly from the diff — must be a partial match of the diff
    reasoning: str                             # Summary of the clause-to-code comparison (1–3 sentences)
    fp_note: str | None = None                 # False positive check notes (e.g. result of reviewing exception clauses)


class GapReport(BaseModel):
    """Output of ⑤ compose_comment (gap path) — honest report of a guideline gap."""
    pattern_summary: str                       # Summary of the PR pattern that has no guideline
    queries_tried: list[str]                   # Search queries tried (including re-queries)
    nearest_rule_ids: list[str] = Field(default_factory=list)  # Rules that came close but fell short
    proposed_rule_md: str                      # Draft proposal for a new guideline (markdown)


# ── LangGraph State (node I/O — 1:1 with the table in brief §3) ─────────────

class ReviewState(TypedDict, total=False):
    # Input (same keys as ReviewInput)
    diff: str
    file_paths: list[str]
    repo_meta: dict
    # ⓪ assemble_input
    pr_context: str            # diff + full text of changed files (or the context around functions)
    # ① extract_concepts
    concepts: list[Concept]
    queries: list[str]
    # ② retrieve (top-k 5/query, dedup)
    chunks: list[Chunk]
    # ③ check_sufficiency
    route: Route               # proceed / requery / gap_report
    requery_count: int         # At most 1 in total across the pipeline (brief §3)
    # ④ judge
    findings: list[Finding]
    # ⑤ compose_comment
    comment_md: str
    gap_report: GapReport | None


# ── Golden set labels (golden/pr_NNN/label.yaml — gate 1) ──────────────────

class ExpectedFinding(BaseModel):
    rule_id: str
    verdict: Verdict


class GoldenLabel(BaseModel):
    """label.yaml schema.

    yaml notation:
      expected: [{rule_id: CONV-API-001, verdict: violation}]   # violation
      expected: []                                              # clean (nothing to report)
      expected: gap                                             # a guideline gap report is expected
    """
    expected: list[ExpectedFinding] | Literal["gap"]
