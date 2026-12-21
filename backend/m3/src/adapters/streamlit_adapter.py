"""Streamlit adapter — boundary between app/streamlit_app.py (owned by session B) and the pipeline.

Session B calls only review() in this module (must not depend on src internals).
"""
from __future__ import annotations

from contracts import ReviewInput, ReviewOutput


def review(diff: str, file_paths: list[str], repo_meta: dict | None = None) -> ReviewOutput:
    """UI input → one pipeline run. Implemented in D2 (main session)."""
    from src.graph import run_review

    return run_review(ReviewInput(diff=diff, file_paths=file_paths, repo_meta=repo_meta or {}))


def review_traced(
    diff: str, file_paths: list[str], repo_meta: dict | None = None,
) -> tuple[ReviewOutput, list[dict], dict]:
    """review() + node execution trace + RAGAS scores — for the D5 timeline. The review() contract does not change."""
    from src.graph import run_review_traced

    return run_review_traced(
        ReviewInput(diff=diff, file_paths=file_paths, repo_meta=repo_meta or {})
    )
