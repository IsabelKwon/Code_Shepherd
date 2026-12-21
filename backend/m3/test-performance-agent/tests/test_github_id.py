"""Columns unified with Dev2 — Issue.github_id (author's GitHub ID) TDD.

github_id = the PR author's GitHub ID (string). main.run fills it on every issue from
dev3_input.developer.id (repo/PR-level info). No LLM.
"""
from pathlib import Path

from contracts import Developer, Dev3Input, Issue, RepoInfo

SAMPLE_REPO = Path(__file__).parent / "fixtures" / "sample_repo"


def test_issue_github_id_default_empty():
    i = Issue(severity="Minor", file="x.py", message="m", rule_id="R")
    assert i.github_id == ""


def test_main_run_fills_github_id_from_developer():
    from main import run
    diff = (SAMPLE_REPO.parent / "sample_pr.diff").read_text(encoding="utf-8")
    inp = Dev3Input(
        task_id="t", scan_id=1, pr_id="P", pr_diff=diff,
        repo=RepoInfo(clone_url="", commit_sha=""),
        developer=Developer(id="kskt1234"),
    )
    outputs = run(inp, str(SAMPLE_REPO))
    all_issues = [i for o in outputs for i in o.issues]
    assert all_issues, "there must be an issue"
    assert all(i.github_id == "kskt1234" for i in all_issues)
