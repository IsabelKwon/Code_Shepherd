"""m3 app endpoints → contract tests of the real analysis adapter.

External dependencies (clone, docker, embed, run) are isolated by monkeypatching the app.main._analyze_pr seam.
- /verify/tests        → returns only test_verification issues as IssueItem
- /analyze/performance → returns only performance issues
- request without repo (clone_url) → empty issues + 200 (nothing made up)
"""
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

import app.main as appmain
from app.main import app

PAYLOAD = {
    "task_id": "t-100",
    "pr_id": "77",
    "pr_diff": "diff --git a/src/a.py b/src/a.py\n+code",
    "clone_url": "https://github.com/example/repo",
    "commit_sha": "abc123",
    "developer": {"id": "junior_dev_01"},
}


def _issue(severity, file, line, message, rule_id, suggestion):
    # The real Dev3 Issue has extra fields such as keyword/code_context/rag_context
    # → they must be dropped in the IssueItem mapping (checks contract compliance).
    return SimpleNamespace(
        severity=severity, file=file, line=line, message=message,
        rule_id=rule_id, suggestion=suggestion,
        keyword="대분류", code_context="함수설명", rag_context="사내가이드",
    )


def _fake_outputs():
    tv = SimpleNamespace(agent="test_verification", issues=[
        _issue("Minor", "src/a.py", 10, "커버리지 20% < 80%", "TEST-001", "테스트 추가"),
    ])
    perf = SimpleNamespace(agent="performance", issues=[
        _issue("Major", "src/b.py", 20, "N+1 쿼리", "PERF-002", "배치 조회"),
        _issue("Minor", "src/b.py", 30, "O(n^2)", "PERF-001", "자료구조 변경"),
    ])
    return [tv, perf]


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.mark.asyncio
async def test_verify_tests_maps_test_verification_only(client, monkeypatch):
    monkeypatch.setattr(appmain, "_analyze_pr", lambda payload: _fake_outputs(), raising=False)
    resp = await client.post("/verify/tests", json=PAYLOAD)
    assert resp.status_code == 200
    data = resp.json()
    assert data["task_id"] == "t-100"
    assert data["agent"] == "test_verification"
    assert len(data["issues"]) == 1                       # performance issues are excluded
    it = data["issues"][0]
    assert it == {
        "severity": "Minor", "line": 10, "file": "src/a.py",
        "message": "커버리지 20% < 80%", "rule_id": "TEST-001", "suggestion": "테스트 추가",
    }
    assert "keyword" not in it and "rag_context" not in it  # Fields outside the contract are dropped
    assert data["summary"] == {"critical": 0, "major": 0, "minor": 1}


@pytest.mark.asyncio
async def test_analyze_performance_maps_performance_only(client, monkeypatch):
    monkeypatch.setattr(appmain, "_analyze_pr", lambda payload: _fake_outputs(), raising=False)
    resp = await client.post("/analyze/performance", json=PAYLOAD)
    assert resp.status_code == 200
    data = resp.json()
    assert data["agent"] == "performance"
    assert len(data["issues"]) == 2                       # test_verification is excluded
    assert {i["rule_id"] for i in data["issues"]} == {"PERF-002", "PERF-001"}
    assert data["summary"] == {"critical": 0, "major": 1, "minor": 1}


@pytest.mark.asyncio
async def test_no_repo_returns_empty_issues_200(client):
    payload = {"task_id": "t-101", "pr_id": "78", "pr_diff": "diff --git ..."}  # No clone_url
    resp = await client.post("/verify/tests", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["issues"] == []
    assert data["summary"] == {"critical": 0, "major": 0, "minor": 0}
