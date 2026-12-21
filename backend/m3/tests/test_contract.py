"""Contract tests — m3 endpoints."""

from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient

import app.main as appmain
from app.main import app

VERIFY_PAYLOAD = {
    "task_id": "t-002",
    "pr_id": "43",
    "pr_diff": "diff --git ...",
}

# The shape M1 sends (repo fields filled). Pins m1 keys == keys read by m3.
REPO_PAYLOAD = {
    "task_id": "t-200",
    "pr_id": "4",
    "pr_diff": "diff --git a/src/x.py b/src/x.py\n+code",  # Body (not a URL)
    "clone_url": "https://github.com/owner/repo.git",
    "commit_sha": "27f5c96142260206ce714da1294aefbbddb0f4f6",
    "developer": {"id": "dev-9"},
}


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


@pytest.mark.asyncio
async def test_health(client):
    resp = await client.get("/health")
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_verify_tests_contract(client):
    resp = await client.post("/verify/tests", json=VERIFY_PAYLOAD)
    assert resp.status_code == 200
    data = resp.json()
    assert data["task_id"] == "t-002"
    assert data["agent"] == "test_verification"
    assert "issues" in data


@pytest.mark.asyncio
async def test_analyze_performance_contract(client):
    resp = await client.post("/analyze/performance", json=VERIFY_PAYLOAD)
    assert resp.status_code == 200
    assert resp.json()["agent"] == "performance"


# ---------------------------------------------------------------------------
# Contract mapping regression — do the repo fields filled by m1 flow into RepoInfo and Dev3Input?
# (If an m1 key changes, this test breaks so we know right away)
# ---------------------------------------------------------------------------

def _fake_outputs():
    perf = SimpleNamespace(agent="performance", issues=[
        SimpleNamespace(
            severity="Major", file="src/x.py", line=8, message="N+1",
            rule_id="PERF-002", suggestion="배치 조회",
        ),
    ])
    tv = SimpleNamespace(agent="test_verification", issues=[])
    return [tv, perf]


@pytest.mark.asyncio
async def test_repo_fields_flow_into_repoinfo_and_dev3input(client, monkeypatch):
    """clone_url/commit_sha → RepoInfo, pr_diff/pr_id/developer → passed correctly to Dev3Input.

    The real clone and run are isolated by monkeypatching the seams (_dev3_prepare_repo, _dev3_run), and the arguments are captured.
    """
    captured: dict = {}

    def fake_prepare(repo):
        captured["repo"] = repo
        return "/tmp/dev3_fake_work_dir"

    def fake_run(dev3_input, work_dir):
        captured["inp"] = dev3_input
        captured["work_dir"] = work_dir
        return _fake_outputs()

    monkeypatch.setattr(appmain, "_dev3_prepare_repo", fake_prepare)
    monkeypatch.setattr(appmain, "_dev3_run", fake_run)
    # The coverage seam (docker) is isolated as a no-op in unit tests
    monkeypatch.setattr(appmain, "_dev3_measure_coverage", lambda work_dir: None)

    resp = await client.post("/analyze/performance", json=REPO_PAYLOAD)
    assert resp.status_code == 200

    repo = captured["repo"]
    inp = captured["inp"]
    # RepoInfo mapping (pins the m1 keys)
    assert repo.clone_url == REPO_PAYLOAD["clone_url"]
    assert repo.commit_sha == REPO_PAYLOAD["commit_sha"]
    # Dev3Input mapping
    assert inp.repo.clone_url == REPO_PAYLOAD["clone_url"]
    assert inp.repo.commit_sha == REPO_PAYLOAD["commit_sha"]
    assert inp.pr_diff == REPO_PAYLOAD["pr_diff"]   # A body (not a URL) is passed unchanged
    assert inp.pr_id == "4"
    assert inp.developer.id == "dev-9"
    assert captured["work_dir"] == "/tmp/dev3_fake_work_dir"

    # Also check the fake AgentOutput → IssueItem mapping
    data = resp.json()
    assert data["agent"] == "performance"
    assert [i["rule_id"] for i in data["issues"]] == ["PERF-002"]
    assert data["summary"] == {"critical": 0, "major": 1, "minor": 0}


@pytest.mark.asyncio
async def test_minimal_payload_backward_compat_empty_issues(client):
    """Minimal payload without repo fields (backward compatible) → cannot clone → empty issues + 200 (nothing made up)."""
    resp = await client.post("/analyze/performance", json=VERIFY_PAYLOAD)
    assert resp.status_code == 200
    data = resp.json()
    assert data["issues"] == []
    assert data["summary"] == {"critical": 0, "major": 0, "minor": 0}


# ---------------------------------------------------------------------------
# Defensive pr_diff — if the value starts with 'http', fetch once and replace with the body (honest empty string on failure)
# ---------------------------------------------------------------------------

def test_resolve_pr_diff_passthrough_when_body():
    body = "diff --git a/x b/x\n+1"
    assert appmain._resolve_pr_diff(body) == body


def test_resolve_pr_diff_fetches_when_url(monkeypatch):
    fetched = b"diff --git a/y.py b/y.py\n+2"

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return fetched

    monkeypatch.setattr(
        appmain.urllib.request, "urlopen", lambda req, timeout=None: _FakeResp()
    )
    out = appmain._resolve_pr_diff("https://github.com/o/r/pull/4.diff")
    assert out == fetched.decode("utf-8")


def test_resolve_pr_diff_empty_on_fetch_failure(monkeypatch):
    def _boom(req, timeout=None):
        raise OSError("network down")

    monkeypatch.setattr(appmain.urllib.request, "urlopen", _boom)
    # Failure → empty string (never makes up a diff)
    assert appmain._resolve_pr_diff("http://example.com/x.diff") == ""
