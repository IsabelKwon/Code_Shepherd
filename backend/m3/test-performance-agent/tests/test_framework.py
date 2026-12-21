"""Columns unified with Dev2 — programming_language, framework, framework_version TDD.

Parses the Python framework and version from requirements.txt (etc.) and fills them on every issue.
Repo-level info, so test/performance issues are all filled the same way. No LLM (file parsing = fact).
"""
import textwrap
from pathlib import Path

from contracts import (AgentOutput, Developer, Dev3Input, Issue, RepoInfo,
                       SummaryCount)

SAMPLE_REPO = Path(__file__).parent / "fixtures" / "sample_repo"


def _repo(tmp_path, requirements: str | None) -> str:
    if requirements is not None:
        (tmp_path / "requirements.txt").write_text(
            textwrap.dedent(requirements), encoding="utf-8")
    return str(tmp_path)


# ─── 0) model default ─────────────────────────────────────────────────────────
def test_issue_framework_fields_default_empty():
    i = Issue(severity="Minor", file="x.py", message="m", rule_id="R")
    assert i.programming_language == ""
    assert i.framework == ""
    assert i.framework_version == ""


# ─── 1) parses a django version pin ───────────────────────────────────────────
def test_detect_django_with_version(tmp_path):
    from enrich.framework import detect
    repo = _repo(tmp_path, """
        Django==4.2.1
        psycopg2-binary==2.9.9
    """)
    lang, fw, ver = detect(repo)
    assert lang == "python"
    assert fw == "django"
    assert ver == "4.2.1"


# ─── 2) flask, no version ─────────────────────────────────────────────────────
def test_detect_flask_no_version(tmp_path):
    from enrich.framework import detect
    repo = _repo(tmp_path, "flask\nrequests>=2.0\n")
    lang, fw, ver = detect(repo)
    assert lang == "python"
    assert fw == "flask"
    assert ver == ""


# ─── 3) several frameworks → priority (django > fastapi > flask) ──────────────
def test_detect_priority(tmp_path):
    from enrich.framework import detect
    repo = _repo(tmp_path, "flask==2.0\nfastapi==0.110.0\n")
    _, fw, ver = detect(repo)
    assert fw == "fastapi"
    assert ver == "0.110.0"


# ─── 4) no requirements → everything empty ────────────────────────────────────
def test_detect_no_requirements(tmp_path):
    from enrich.framework import detect
    lang, fw, ver = detect(str(tmp_path))
    assert (lang, fw, ver) == ("", "", "")


# ─── 5) requirements without a framework → only language is python ────────────
def test_detect_python_without_framework(tmp_path):
    from enrich.framework import detect
    repo = _repo(tmp_path, "requests==2.31.0\nnumpy\n")
    lang, fw, ver = detect(repo)
    assert lang == "python"
    assert fw == ""
    assert ver == ""


# ─── 6) augment_issues: fills every issue the same way ────────────────────────
def test_augment_fills_all_issues(tmp_path):
    from enrich import framework
    repo = _repo(tmp_path, "Django==4.2.1\n")
    issues = [
        Issue(severity="Major", file="a.py", line=1, message="m", rule_id="PERF-001"),
        Issue(severity="Minor", file="b.py", line=None, message="m", rule_id="TEST-001"),
    ]
    framework.augment_issues(issues, repo)
    for i in issues:
        assert i.programming_language == "python"
        assert i.framework == "django"
        assert i.framework_version == "4.2.1"


# ─── 7) without requirements, augment does nothing ────────────────────────────
def test_augment_noop_without_requirements(tmp_path):
    from enrich import framework
    issue = Issue(severity="Minor", file="a.py", line=1, message="m", rule_id="PERF-001")
    framework.augment_issues([issue], str(tmp_path))
    assert issue.programming_language == ""
    assert issue.framework == ""


# ─── 8) connected through to main.run — programming_language on every issue ───
def test_main_run_populates_framework():
    from main import run
    diff = (SAMPLE_REPO.parent / "sample_pr.diff").read_text(encoding="utf-8")
    inp = Dev3Input(
        task_id="t", scan_id=1, pr_id="P", pr_diff=diff,
        repo=RepoInfo(clone_url="", commit_sha=""), developer=Developer(id="d"),
    )
    outputs = run(inp, str(SAMPLE_REPO))
    all_issues = [i for o in outputs for i in o.issues]
    assert all_issues, "there must be an issue"
    # If sample_repo has a requirements.txt, python is filled in
    assert all(i.programming_language == "python" for i in all_issues)
