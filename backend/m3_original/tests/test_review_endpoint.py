"""Contract tests for m3 /review (aggregate→comment→post→save) + GET /review.

External dependencies (github_poster, llm_refiner, persist) are isolated by monkeypatching the app.main seams.
- Checks that the verdict is produced by the real pr-comment-agent aggregator (reuse).
- Checks that posting and saving are called and the verdict is returned.
- No token/posting failure → comment_posted=false + reason, no exception (honest).
- GET /review: returns the saved result / empty result if there is none.
"""
import sys

import pytest
from httpx import ASGITransport, AsyncClient

import app.main as appmain
from app.main import app


def test_review_aggregate_survives_tp_at_path_front():
    """Order regression: even when persist/get have put _TP (test-performance-agent) first in sys.path,
    _review_aggregate must import contracts (CombinedIssue) of pr-comment-agent correctly.
    (Previously, with _TP first, 'from contracts import CombinedIssue' resolved to _TP/contracts.py and caused
     ImportError → /review 500.)"""
    sys.path.insert(0, appmain._TP)  # Reproduce the pollution
    try:
        verdict, combined = appmain._review_aggregate(
            [
                {
                    "agent": "performance",
                    "issues": [
                        {
                            "severity": "Critical",
                            "file": "a.py",
                            "line": 1,
                            "message": "m",
                            "rule_id": "PERF-001",
                            "suggestion": "",
                        }
                    ],
                }
            ]
        )
        assert verdict == "escalate"
        assert len(combined) == 1
    finally:
        while appmain._TP in sys.path:
            sys.path.remove(appmain._TP)


def _result(agent, issues):
    """dict in the shape of M2AnalyzeResponse / M3VerifyResponse."""
    return {
        "task_id": "t-1",
        "agent": agent,
        "issues": issues,
        "summary": {"critical": 0, "major": 0, "minor": 0},
        "execution_ms": 0,
    }


def _issue(severity, rule_id, file="src/a.py", line=10, message="문제", suggestion="고치세요"):
    return {
        "severity": severity, "line": line, "file": file,
        "message": message, "rule_id": rule_id, "suggestion": suggestion,
    }


def _request(**results):
    """results: some of static_analysis/security_scan/test_verification/performance."""
    body = {
        "task_id": "task-1",
        "pr_id": "5",
        "repository": "octocat/hello",
        "pr_number": 5,
        "developer": {"id": "junior_dev_01", "skill_level": "junior"},
    }
    body.update(results)
    return body


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.fixture
def spies(monkeypatch):
    """Replaces the refine, post and persist seams with spies. The verdict (aggregate) keeps its real logic."""
    calls = {"refine": [], "post": [], "persist": []}

    def fake_refine(combined, verdict, skill):
        calls["refine"].append((list(combined), verdict, skill))
        return "## 자동 리뷰\n본문"

    def fake_post(owner, repo, pr_number, body):
        calls["post"].append((owner, repo, pr_number, body))
        return {"posted": True, "url": "https://github.com/octocat/hello/pull/5#issuecomment-1", "reason": "github"}

    def fake_persist(owner, repo, pr_number, verdict, comment, issues):
        calls["persist"].append((owner, repo, pr_number, verdict, comment, list(issues)))
        return True

    monkeypatch.setattr(appmain, "_review_refine", fake_refine)
    monkeypatch.setattr(appmain, "_review_post_comment", fake_post)
    monkeypatch.setattr(appmain, "_review_persist", fake_persist)
    return calls


@pytest.mark.asyncio
async def test_review_escalate_on_critical(client, spies):
    """1 Critical → escalate. Posting and saving are called; comment_posted/url/persisted are set."""
    payload = _request(security_scan=_result("security_scan", [_issue("Critical", "SEC-001")]))
    resp = await client.post("/review", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["task_id"] == "task-1"
    assert data["pr_id"] == "5"
    assert data["verdict"] == "escalate"          # Verdict of the real aggregator
    assert data["comment_posted"] is True
    assert data["comment_url"].endswith("#issuecomment-1")
    assert data["persisted"] is True

    # Posting called — passes owner/repo/pr_number + the generated comment body
    assert len(spies["post"]) == 1
    owner, repo, pr_number, body = spies["post"][0]
    assert (owner, repo, pr_number) == ("octocat", "hello", 5)
    assert body == "## 자동 리뷰\n본문"
    # Saving called — verdict + comment + issues
    assert len(spies["persist"]) == 1
    assert spies["persist"][0][3] == "escalate"


@pytest.mark.asyncio
async def test_review_rework_on_three_major(client, spies):
    """3 different Majors → rework."""
    issues = [_issue("Major", f"PERF-{n}", line=n) for n in (1, 2, 3)]
    payload = _request(performance=_result("performance", issues))
    resp = await client.post("/review", json=payload)
    assert resp.status_code == 200
    assert resp.json()["verdict"] == "rework"


@pytest.mark.asyncio
async def test_review_lgtm_on_minor_only(client, spies):
    """Only Minor → lgtm."""
    payload = _request(test_verification=_result("test_verification", [_issue("Minor", "TEST-001")]))
    resp = await client.post("/review", json=payload)
    assert resp.status_code == 200
    assert resp.json()["verdict"] == "lgtm"


@pytest.mark.asyncio
async def test_review_no_results_lgtm(client, spies):
    """All 4 results missing → empty issues → lgtm, no exception."""
    resp = await client.post("/review", json=_request())
    assert resp.status_code == 200
    assert resp.json()["verdict"] == "lgtm"


@pytest.mark.asyncio
async def test_review_post_failure_is_honest(client, monkeypatch):
    """Posting failure/no token → comment_posted=False + reason, no exception.

    Uses the real _review_post_comment seam, but makes only the inner GitHub call (_gh_post) fail
    to check the seam's honest-skip logic. (refine and persist are lightweight spies)
    """
    def failing_gh_post(owner, repo, pr_number, body):
        raise RuntimeError("GitHub 인증 실패 (401)")

    monkeypatch.setattr(appmain, "_review_refine", lambda c, v, s: "본문")
    monkeypatch.setattr(appmain, "_review_persist", lambda *a, **k: True)
    monkeypatch.setattr(appmain, "_gh_post", failing_gh_post)

    payload = _request(security_scan=_result("security_scan", [_issue("Critical", "SEC-001")]))
    resp = await client.post("/review", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["verdict"] == "escalate"
    assert data["comment_posted"] is False
    assert data["comment_url"] is None


def test_gh_post_dry_run_not_counted_as_posted(monkeypatch):
    """Without a token, dry_run is not a real post → posted False (never fakes a post)."""
    monkeypatch.setattr(appmain, "_gh_post", lambda o, r, n, b: {"mode": "dry_run", "path": "x"})
    res = appmain._review_post_comment("octocat", "hello", 5, "본문")
    assert res["posted"] is False
    assert res["url"] is None


def test_gh_post_github_builds_comment_url(monkeypatch):
    """Real post (mode=github) → posted True + builds the issuecomment URL."""
    monkeypatch.setattr(appmain, "_gh_post", lambda o, r, n, b: {"mode": "github", "comment_id": 999})
    res = appmain._review_post_comment("octocat", "hello", 5, "본문")
    assert res["posted"] is True
    assert res["url"] == "https://github.com/octocat/hello/pull/5#issuecomment-999"


@pytest.mark.asyncio
async def test_get_review_returns_stored(client, monkeypatch):
    """GET /review/{owner}/{repo}/{pr} → returns the saved {verdict, comment, issues}."""
    stored = {"verdict": "rework", "comment": "본문", "issues": [{"rule_id": "PERF-1"}]}
    monkeypatch.setattr(appmain, "_get_stored_review", lambda o, r, n: stored)
    resp = await client.get("/review/octocat/hello/5")
    assert resp.status_code == 200
    data = resp.json()
    assert data["found"] is True
    assert data["verdict"] == "rework"
    assert data["comment"] == "본문"
    assert data["issues"] == [{"rule_id": "PERF-1"}]


@pytest.mark.asyncio
async def test_get_review_empty_when_missing(client, monkeypatch):
    """Nothing saved → empty result (found False), 200."""
    monkeypatch.setattr(appmain, "_get_stored_review", lambda o, r, n: None)
    resp = await client.get("/review/octocat/hello/404")
    assert resp.status_code == 200
    data = resp.json()
    assert data["found"] is False
    assert data["verdict"] is None
    assert data["issues"] == []
