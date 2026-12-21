"""Contract tests — /api/learn, /api/pr/{scan_id}, /api/complete (T2 routes + T4 JWT auth, mock-based)."""

import asyncio
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import routes
from app.main import app
from app.models.curriculum_plan import CurriculumPlan
from app.models.review_issue import ReviewIssue
from app.pipeline.curator_agent import GEMINI_TIMEOUT_SECONDS
from shared.auth import get_current_user
from shared.db import get_session

USER_ID = uuid.uuid4()
PR_ID = uuid.uuid4()
NOW = datetime(2026, 6, 7, 12, 0, tzinfo=UTC)


def make_issue(**overrides) -> ReviewIssue:
    defaults = dict(
        id=uuid.uuid4(),
        pull_request_id=PR_ID,
        user_id=USER_ID,
        severity="critical",
        keyword="SQL Injection",
    )
    defaults.update(overrides)
    return ReviewIssue(**defaults)


def make_plan(issue_id: uuid.UUID, **overrides) -> CurriculumPlan:
    defaults = dict(
        id=uuid.uuid4(),
        issue_id=issue_id,
        status="pending",
        llm_fallback=False,
        error_message=None,
        card_content=None,
        completed_at=None,
    )
    defaults.update(overrides)
    return CurriculumPlan(**defaults)


@pytest.fixture
def auth_override():
    app.dependency_overrides[get_current_user] = lambda: {"sub": str(USER_ID)}
    yield
    app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def session_override():
    fake_session = AsyncMock()
    app.dependency_overrides[get_session] = lambda: fake_session
    yield fake_session
    app.dependency_overrides.pop(get_session, None)


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


# ---------------------------------------------------------------------------
# Auth gate — 401 when called without a Bearer token (T4 acceptance criterion)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_post_learn_without_token_returns_401(client, session_override):
    resp = await client.post("/api/learn", json={})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_get_pr_without_token_returns_401(client, session_override):
    resp = await client.get(f"/api/pr/{PR_ID}")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_post_complete_without_token_returns_401(client, session_override):
    resp = await client.post("/api/complete", json={"plan_id": str(uuid.uuid4())})
    assert resp.status_code == 401


# ---------------------------------------------------------------------------
# _find_latest_pr_id — decides the "latest PR" by review_issue.created_at (D19)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_find_latest_pr_id_queries_review_issue_not_pull_requests():
    """Finds the latest PR by review_issue.created_at (owned by m4, registered in the ORM) instead of
    pull_requests.submitted_at (owned by another module, raw SQL) — this avoids picking a newer PR that was submitted
    but whose review (review_issue) has not finished yet as the "latest", which would leave 0 top3 issues."""
    fake_session = AsyncMock()
    fake_session.execute = AsyncMock(return_value=SimpleNamespace(first=lambda: (PR_ID,)))

    pr_id = await routes._find_latest_pr_id(fake_session, USER_ID)

    assert pr_id == PR_ID
    executed_stmt = fake_session.execute.call_args[0][0]
    compiled_sql = str(executed_stmt).lower()
    assert "review_issue" in compiled_sql
    assert "pull_requests" not in compiled_sql


@pytest.mark.asyncio
async def test_find_latest_pr_id_returns_none_when_user_has_no_review_issues():
    fake_session = AsyncMock()
    fake_session.execute = AsyncMock(return_value=SimpleNamespace(first=lambda: None))

    pr_id = await routes._find_latest_pr_id(fake_session, USER_ID)

    assert pr_id is None


# ---------------------------------------------------------------------------
# _find_top3_issues / _load_issues_with_plans — created_at DESC first, severity_rank is the
# tiebreaker (D38: within the same PR, show the issues inserted by the latest scan first)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_find_top3_issues_orders_by_created_at_desc_before_severity_rank():
    """When a PR has both old rows and new rows from a re-scan, issues with a more recent created_at
    come first even if their severity is lower (D38) — severity_rank (CASE) must act as a tiebreaker only
    when created_at is equal."""
    fake_session = AsyncMock()
    fake_session.execute = AsyncMock(return_value=SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: [])))

    await routes._find_top3_issues(fake_session, PR_ID)

    executed_stmt = fake_session.execute.call_args[0][0]
    order_by_clause = str(executed_stmt).split("ORDER BY")[1]
    created_at_pos = order_by_clause.find("created_at")
    case_pos = order_by_clause.find("CASE")

    assert created_at_pos != -1
    assert case_pos != -1
    assert created_at_pos < case_pos
    assert "created_at DESC" in order_by_clause


@pytest.mark.asyncio
async def test_load_issues_with_plans_orders_by_created_at_desc_before_severity_rank():
    """The issue order in GET /api/pr/{scan_id} must also be created_at DESC first with severity_rank as the
    tiebreaker, the same as _find_top3_issues (D38)."""
    fake_session = AsyncMock()
    fake_session.execute = AsyncMock(return_value=SimpleNamespace(all=lambda: []))

    await routes._load_issues_with_plans(fake_session, PR_ID)

    executed_stmt = fake_session.execute.call_args[0][0]
    order_by_clause = str(executed_stmt).split("ORDER BY")[1]
    created_at_pos = order_by_clause.find("created_at")
    case_pos = order_by_clause.find("CASE")

    assert created_at_pos != -1
    assert case_pos != -1
    assert created_at_pos < case_pos
    assert "created_at DESC" in order_by_clause


# ---------------------------------------------------------------------------
# POST /api/learn
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_post_learn_no_pr_returns_404(client, auth_override, session_override):
    with patch.object(routes, "_find_latest_pr_id", new=AsyncMock(return_value=None)):
        resp = await client.post("/api/learn", json={})

    assert resp.status_code == 404
    assert resp.json()["detail"] == "제출된 PR이 없습니다. PR을 먼저 제출해 주세요."


@pytest.mark.asyncio
async def test_post_learn_new_returns_202_with_plan_ids(client, auth_override, session_override):
    issues = [make_issue() for _ in range(3)]
    plans = [make_plan(issue.id) for issue in issues]

    with (
        patch.object(routes, "_find_latest_pr_id", new=AsyncMock(return_value=PR_ID)),
        patch.object(routes, "_find_top3_issues", new=AsyncMock(return_value=issues)),
        patch.object(routes, "_find_existing_plans", new=AsyncMock(return_value=[])),
        patch.object(routes, "_create_pending_plans", new=AsyncMock(return_value=plans)),
        patch.object(routes, "_run_card_generation", new=AsyncMock()),
    ):
        resp = await client.post("/api/learn", json={})

    assert resp.status_code == 202
    body = resp.json()
    assert body["scan_id"] == str(PR_ID)
    assert sorted(body["plan_ids"]) == sorted(str(p.id) for p in plans)


@pytest.mark.asyncio
async def test_post_learn_duplicate_returns_200_with_existing_plan_ids(client, auth_override, session_override):
    issues = [make_issue() for _ in range(3)]
    existing_plans = [make_plan(issue.id, status="completed") for issue in issues]

    with (
        patch.object(routes, "_find_latest_pr_id", new=AsyncMock(return_value=PR_ID)),
        patch.object(routes, "_find_top3_issues", new=AsyncMock(return_value=issues)),
        patch.object(routes, "_find_existing_plans", new=AsyncMock(return_value=existing_plans)),
        patch.object(routes, "_create_pending_plans", new=AsyncMock()) as create_mock,
    ):
        resp = await client.post("/api/learn", json={})
        create_mock.assert_not_called()

    assert resp.status_code == 200
    body = resp.json()
    assert body["scan_id"] == str(PR_ID)
    assert sorted(body["plan_ids"]) == sorted(str(p.id) for p in existing_plans)


@pytest.mark.asyncio
async def test_post_learn_resets_failed_plans_to_pending_and_retriggers_generation(
    client, auth_override, session_override
):
    """D4 addition — if an existing plan has status='failed', the row is set back to 'pending' and its
    review_issue is passed again to re-trigger _run_card_generation. Recording status='failed' must not
    block regeneration forever (completed/pending plans are left as they are)."""
    issues = [make_issue() for _ in range(3)]
    existing_plans = [
        make_plan(issues[0].id, status="completed"),
        make_plan(issues[1].id, status="failed", error_message="Gemini 응답 시간 초과 (60s)"),
        make_plan(issues[2].id, status="pending"),
    ]

    with (
        patch.object(routes, "_find_latest_pr_id", new=AsyncMock(return_value=PR_ID)),
        patch.object(routes, "_find_top3_issues", new=AsyncMock(return_value=issues)),
        patch.object(routes, "_find_existing_plans", new=AsyncMock(return_value=existing_plans)),
        patch.object(routes, "_create_pending_plans", new=AsyncMock()) as create_mock,
        patch.object(routes, "_run_card_generation", new=AsyncMock()) as generation_mock,
    ):
        resp = await client.post("/api/learn", json={})
        create_mock.assert_not_called()

    assert resp.status_code == 200
    body = resp.json()
    assert body["scan_id"] == str(PR_ID)
    assert sorted(body["plan_ids"]) == sorted(str(p.id) for p in existing_plans)

    failed_plan = existing_plans[1]
    assert failed_plan.status == "pending"
    assert failed_plan.error_message is None

    # completed/pending plans are left as they are
    assert existing_plans[0].status == "completed"
    assert existing_plans[2].status == "pending"

    generation_mock.assert_called_once_with([(failed_plan.id, issues[1])])


@pytest.mark.asyncio
async def test_post_learn_race_condition_returns_200_with_winner_plan_ids(client, auth_override, session_override):
    """Concurrent request race condition (T5/D5) — the plan did not exist at the first lookup, but another request
    created it just before the INSERT. With ON CONFLICT DO NOTHING an empty list comes back without an IntegrityError,
    so the winner's plan is fetched again and returned as-is — card generation is not triggered twice either."""
    issues = [make_issue() for _ in range(3)]
    winner_plans = [make_plan(issue.id) for issue in issues]

    with (
        patch.object(routes, "_find_latest_pr_id", new=AsyncMock(return_value=PR_ID)),
        patch.object(routes, "_find_top3_issues", new=AsyncMock(return_value=issues)),
        patch.object(routes, "_find_existing_plans", new=AsyncMock(side_effect=[[], winner_plans])),
        patch.object(routes, "_create_pending_plans", new=AsyncMock(return_value=[])),
        patch.object(routes, "_run_card_generation", new=AsyncMock()) as generation_mock,
    ):
        resp = await client.post("/api/learn", json={})
        generation_mock.assert_not_called()

    assert resp.status_code == 200
    body = resp.json()
    assert body["scan_id"] == str(PR_ID)
    assert sorted(body["plan_ids"]) == sorted(str(p.id) for p in winner_plans)


# ---------------------------------------------------------------------------
# GET /api/pr/{scan_id}
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_pr_returns_issues_with_plans(client, auth_override, session_override):
    issue_with_plan = make_issue(keyword="SQL Injection", severity="critical")
    plan = make_plan(
        issue_with_plan.id, status="completed", card_content={"explanation": "..."}, ragas_reason="low_faithfulness"
    )
    issue_without_plan = make_issue(keyword="Naming Convention", severity="low")

    rows = [(issue_with_plan, plan), (issue_without_plan, None)]

    with patch.object(routes, "_load_issues_with_plans", new=AsyncMock(return_value=rows)):
        resp = await client.get(f"/api/pr/{PR_ID}")

    assert resp.status_code == 200
    body = resp.json()
    assert len(body["issues"]) == 2

    first = body["issues"][0]
    assert first["id"] == str(issue_with_plan.id)
    assert first["keyword"] == "SQL Injection"
    assert first["plan"]["id"] == str(plan.id)
    assert first["plan"]["status"] == "completed"
    assert first["plan"]["card_content"] == {"explanation": "..."}
    assert first["plan"]["ragas_reason"] == "low_faithfulness"  # T12 — exposes the RAGAS evaluation failure reason as-is

    second = body["issues"][1]
    assert second["id"] == str(issue_without_plan.id)
    assert second["plan"] is None


@pytest.mark.asyncio
async def test_get_pr_exposes_curator_instruction_and_attempt_count(client, auth_override, session_override):
    """T16 — exposes the real values of curriculum_plan.curator_instruction/attempt_count, without placeholders."""
    issue_with_plan = make_issue(keyword="SQL Injection", severity="critical")
    plan = make_plan(
        issue_with_plan.id,
        status="completed",
        card_content={"explanation": "..."},
        curator_instruction={"focus": "파라미터 바인딩"},
        attempt_count=2,
    )

    with patch.object(routes, "_load_issues_with_plans", new=AsyncMock(return_value=[(issue_with_plan, plan)])):
        resp = await client.get(f"/api/pr/{PR_ID}")

    body = resp.json()
    plan_json = body["issues"][0]["plan"]
    assert plan_json["curator_instruction"] == {"focus": "파라미터 바인딩"}
    assert plan_json["attempt_count"] == 2


# ---------------------------------------------------------------------------
# POST /api/complete
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_post_complete_returns_200_with_id_and_completed_at(client, auth_override, session_override):
    plan_id = uuid.uuid4()
    completed_plan = make_plan(uuid.uuid4(), id=plan_id, status="completed", completed_at=NOW)

    with patch.object(routes, "_mark_plan_completed", new=AsyncMock(return_value=completed_plan)):
        resp = await client.post("/api/complete", json={"plan_id": str(plan_id)})

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == str(plan_id)
    assert body["completed_at"] is not None


@pytest.mark.asyncio
async def test_post_complete_unknown_plan_returns_404(client, auth_override, session_override):
    with patch.object(routes, "_mark_plan_completed", new=AsyncMock(return_value=None)):
        resp = await client.post("/api/complete", json={"plan_id": str(uuid.uuid4())})

    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# _mark_plan_completed — completed_at is recorded only the first time, even on repeated completion clicks (T7/D11 idempotent)
# ---------------------------------------------------------------------------

class _FakeCompleteSession:
    def __init__(self, plan):
        self._plan = plan
        self.commit_count = 0

    async def get(self, _model, _plan_id):
        return self._plan

    async def commit(self):
        self.commit_count += 1

    async def refresh(self, _obj):
        pass


@pytest.mark.asyncio
async def test_complete_duplicate_click_is_idempotent():
    """Calling it again for a plan that already has completed_at does not commit again and returns the same value (D11)."""
    plan_id = uuid.uuid4()
    plan = make_plan(uuid.uuid4(), id=plan_id, status="completed")
    session = _FakeCompleteSession(plan)

    first = await routes._mark_plan_completed(session, plan_id)
    assert first.completed_at is not None
    assert session.commit_count == 1

    second = await routes._mark_plan_completed(session, plan_id)
    assert second.completed_at == first.completed_at
    assert session.commit_count == 1  # Not committed again — idempotent


# ---------------------------------------------------------------------------
# _run_card_generation — records the plan as 'failed' when card generation or the DB write fails (T6 catch-all safety net)
# ---------------------------------------------------------------------------

class _FakeCardSession:
    """Async context manager double for the session_factory() used by `_run_card_generation`.

    When commit_exception is set, only the commit_fail_at-th commit() call raises it, reproducing a temporary
    DB outage where "the commit that saves the result fails, but the later commit that records 'failed'
    succeeds".
    """

    def __init__(self, plans_by_id, commit_exception=None, commit_fail_at=None, mistake_count=0, issue_history=()):
        self._plans = plans_by_id
        self.commit_count = 0
        self._commit_exception = commit_exception
        self._commit_fail_at = commit_fail_at
        self._mistake_count = mistake_count
        self._issue_history = list(issue_history)

    async def get(self, _model, plan_id):
        return self._plans.get(plan_id)

    async def execute(self, _stmt):
        """Double for select(func.count()) in _count_user_mistakes() and
        select(keyword, sub_category) in _build_developer_profile() — supports both scalar_one() and all()."""
        return SimpleNamespace(scalar_one=lambda: self._mistake_count, all=lambda: list(self._issue_history))

    async def commit(self):
        self.commit_count += 1
        if self._commit_exception is not None and (
            self._commit_fail_at is None or self.commit_count == self._commit_fail_at
        ):
            raise self._commit_exception

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _FakeEngine:
    async def dispose(self):
        pass


class _FakeAgentHarness:
    """AgentHarness double (T17) — records the constructor kwargs, run() calls and the exception type passed to __aexit__.

    Like the real AgentHarness.__aexit__, it does not swallow exceptions (return False) — _generate_one must not catch
    harness.run() exceptions inside the async with block, so that __aexit__ receives the real exc_type and can
    record status='fail' in agent_traces (§7-4). exit_exc_type is used to verify this.
    """

    last_instance: "_FakeAgentHarness | None" = None

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.run_calls: list[tuple] = []
        self.exit_exc_type = None
        type(self).last_instance = self

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        self.exit_exc_type = exc_type
        return False

    async def run(self, fn, *args, **kwargs):
        self.run_calls.append((fn, args, kwargs))
        return await fn(*args, **kwargs)


def _patch_card_generation_infra(session):
    fake_settings = SimpleNamespace(database_url="postgresql://fake")
    return (
        patch("shared.config.get_settings", return_value=fake_settings),
        patch("shared.db.create_engine_from_url", return_value=_FakeEngine()),
        patch("shared.db.create_session_factory", return_value=lambda: session),
        patch.object(routes, "PgvectorAdapter", return_value=AsyncMock()),
        patch.object(routes, "AgentHarness", _FakeAgentHarness, create=True),
    )


@pytest.mark.asyncio
async def test_run_card_generation_marks_plan_failed_on_generate_card_exception():
    """If generate_card() raises an unexpected exception (Gemini API error etc.), the plan does not stay stuck in 'running'
    but is recorded as 'failed' + error_message (T6 — the outer safety net for the build_card/fallback_card SILENT GAP)."""
    plan_id = uuid.uuid4()
    issue = make_issue()
    plan = make_plan(issue.id, id=plan_id, status="pending")
    session = _FakeCardSession({plan_id: plan})

    p1, p2, p3, p4, p5 = _patch_card_generation_infra(session)
    with p1, p2, p3, p4, p5, patch.object(routes, "generate_card", new=AsyncMock(side_effect=Exception("Gemini API 오류: 429"))):
        await routes._run_card_generation([(plan_id, issue)])

    assert plan.status == "failed"
    assert plan.error_message == "Gemini API 오류: 429"


@pytest.mark.asyncio
async def test_run_card_generation_marks_plan_failed_on_db_write_exception():
    """Even if card generation succeeds but the commit() that saves the result fails (lost PostgreSQL connection etc.),
    the plan is recorded as 'failed' + error_message (T6 — DB write SILENT GAP)."""
    plan_id = uuid.uuid4()
    issue = make_issue()
    plan = make_plan(issue.id, id=plan_id, status="pending")
    generated = make_plan(issue.id, status="completed", card_content={"explanation": "..."})
    # Scenario: the 1st commit (records "running") succeeds, the connection drops on the 2nd commit (saves the result),
    # and the 3rd commit (records "failed") succeeds after the connection recovers
    session = _FakeCardSession({plan_id: plan}, commit_exception=OSError("connection lost"), commit_fail_at=2)

    p1, p2, p3, p4, p5 = _patch_card_generation_infra(session)
    with p1, p2, p3, p4, p5, patch.object(routes, "generate_card", new=AsyncMock(return_value=generated)):
        await routes._run_card_generation([(plan_id, issue)])

    assert plan.status == "failed"
    assert plan.error_message == "connection lost"


@pytest.mark.asyncio
async def test_run_card_generation_passes_counted_mistake_count_to_generate_card():
    """Counts past review_issue rows with the same user_id+keyword (mistake_count, D18) and passes the count to
    generate_card — prevents the omission where depth is always decided with mistake_count=0."""
    plan_id = uuid.uuid4()
    issue = make_issue()
    plan = make_plan(issue.id, id=plan_id, status="pending")
    generated = make_plan(issue.id, status="completed", card_content={"explanation": "..."})
    session = _FakeCardSession({plan_id: plan}, mistake_count=3)

    p1, p2, p3, p4, p5 = _patch_card_generation_infra(session)
    with p1, p2, p3, p4, p5, patch.object(routes, "generate_card", new=AsyncMock(return_value=generated)) as generate_card_mock:
        await routes._run_card_generation([(plan_id, issue)])

    assert generate_card_mock.call_args.kwargs["mistake_count"] == 3


@pytest.mark.asyncio
async def test_run_card_generation_persists_ragas_reason_on_plan():
    """Applies the ragas_reason returned by generate_card() to the pending plan unchanged (T12)."""
    plan_id = uuid.uuid4()
    issue = make_issue()
    plan = make_plan(issue.id, id=plan_id, status="pending")
    generated = make_plan(
        issue.id, status="completed", card_content={"explanation": "..."}, ragas_reason="low_relevancy"
    )
    session = _FakeCardSession({plan_id: plan})

    p1, p2, p3, p4, p5 = _patch_card_generation_infra(session)
    with p1, p2, p3, p4, p5, patch.object(routes, "generate_card", new=AsyncMock(return_value=generated)):
        await routes._run_card_generation([(plan_id, issue)])

    assert plan.ragas_reason == "low_relevancy"


@pytest.mark.asyncio
async def test_run_card_generation_persists_curator_instruction_and_attempt_count_on_plan():
    """Applies the curator_instruction/attempt_count returned by generate_card() to the pending plan unchanged (T16)."""
    plan_id = uuid.uuid4()
    issue = make_issue()
    plan = make_plan(issue.id, id=plan_id, status="pending")
    generated = make_plan(
        issue.id,
        status="completed",
        card_content={"explanation": "..."},
        curator_instruction={"focus": "파라미터 바인딩"},
        attempt_count=2,
    )
    session = _FakeCardSession({plan_id: plan})

    p1, p2, p3, p4, p5 = _patch_card_generation_infra(session)
    with p1, p2, p3, p4, p5, patch.object(routes, "generate_card", new=AsyncMock(return_value=generated)):
        await routes._run_card_generation([(plan_id, issue)])

    assert plan.curator_instruction == {"focus": "파라미터 바인딩"}
    assert plan.attempt_count == 2


@pytest.mark.asyncio
async def test_run_card_generation_passes_developer_profile_to_generate_card():
    """Passes the DeveloperProfile (D22) built from this developer's review_issue history to generate_card (T13) —
    the 5 most recent keywords become past_mistakes, and sub_categories repeated 2 or more times become weak_categories."""
    plan_id = uuid.uuid4()
    issue = make_issue()
    plan = make_plan(issue.id, id=plan_id, status="pending")
    generated = make_plan(issue.id, status="completed", card_content={"explanation": "..."})
    session = _FakeCardSession(
        {plan_id: plan},
        issue_history=[
            ("SQL Injection", "input validation"),
            ("SQL Injection", "input validation"),
            ("Hardcoded Secret", "authentication"),
        ],
    )

    p1, p2, p3, p4, p5 = _patch_card_generation_infra(session)
    with p1, p2, p3, p4, p5, patch.object(routes, "generate_card", new=AsyncMock(return_value=generated)) as generate_card_mock:
        await routes._run_card_generation([(plan_id, issue)])

    profile = generate_card_mock.call_args.kwargs["profile"]
    assert profile["past_mistakes"] == ["SQL Injection", "SQL Injection", "Hardcoded Secret"]
    assert profile["weak_categories"] == ["input validation"]


@pytest.mark.asyncio
async def test_run_card_generation_uses_empty_profile_when_issue_has_no_user():
    """If issue.user_id is None, generate_card is called with an empty DeveloperProfile and no DB history lookup."""
    plan_id = uuid.uuid4()
    issue = make_issue(user_id=None)
    plan = make_plan(issue.id, id=plan_id, status="pending")
    generated = make_plan(issue.id, status="completed", card_content={"explanation": "..."})
    session = _FakeCardSession({plan_id: plan})

    p1, p2, p3, p4, p5 = _patch_card_generation_infra(session)
    with p1, p2, p3, p4, p5, patch.object(routes, "generate_card", new=AsyncMock(return_value=generated)) as generate_card_mock:
        await routes._run_card_generation([(plan_id, issue)])

    assert generate_card_mock.call_args.kwargs["profile"] == {"weak_categories": [], "past_mistakes": []}


# ---------------------------------------------------------------------------
# _run_card_generation — AgentHarness wrapping (T17, GLOBAL_AGENT_RULE §7-2)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_card_generation_wraps_generate_card_in_agent_harness():
    """Wraps the generate_card() call in AgentHarness, passing trace_id/agent_name/task_id/timeout
    (LangSmith trace + agent_traces record, T17), and runs generate_card through harness.run()."""
    plan_id = uuid.uuid4()
    issue = make_issue()
    plan = make_plan(issue.id, id=plan_id, status="pending")
    generated = make_plan(issue.id, status="completed", card_content={"explanation": "..."})
    session = _FakeCardSession({plan_id: plan})

    p1, p2, p3, p4, p5 = _patch_card_generation_infra(session)
    with p1, p2, p3, p4, p5, patch.object(routes, "generate_card", new=AsyncMock(return_value=generated)) as generate_card_mock:
        await routes._run_card_generation([(plan_id, issue)])

    harness = _FakeAgentHarness.last_instance
    assert harness.kwargs["agent_name"] == "generate_card"
    assert harness.kwargs["task_id"] == str(plan_id)
    assert harness.kwargs["trace_id"].startswith(f"pr_{issue.pull_request_id}_generate_card_")
    assert harness.kwargs["db_session_factory"]() is session
    assert harness.kwargs["timeout"] == GEMINI_TIMEOUT_SECONDS * 6
    assert harness.run_calls[0][0] is generate_card_mock
    assert plan.status == "completed"
    assert plan.card_content == {"explanation": "..."}


@pytest.mark.asyncio
async def test_run_card_generation_lets_agent_harness_observe_timeout_and_marks_plan_failed():
    """If generate_card() raises asyncio.TimeoutError, AgentHarness.__aexit__ receives that exception unchanged
    (§7-4 — it is not swallowed inside the async with block) and can record status='fail' in agent_traces,
    and the plan is also left as 'failed' + error_message."""
    plan_id = uuid.uuid4()
    issue = make_issue()
    plan = make_plan(issue.id, id=plan_id, status="pending")
    session = _FakeCardSession({plan_id: plan})

    p1, p2, p3, p4, p5 = _patch_card_generation_infra(session)
    with p1, p2, p3, p4, p5, patch.object(
        routes, "generate_card", new=AsyncMock(side_effect=asyncio.TimeoutError("generate_card timed out"))
    ):
        await routes._run_card_generation([(plan_id, issue)])

    assert plan.status == "failed"
    assert plan.error_message == "generate_card timed out"
    assert _FakeAgentHarness.last_instance.exit_exc_type is asyncio.TimeoutError


# ---------------------------------------------------------------------------
# CORS — the frontend (Vite, http://localhost:5173) calls m4 (http://localhost:8005)
# directly (m4Api in FRONTEND_SPEC Section 0). Because the ports differ, the browser
# sends a preflight (OPTIONS), and without Access-Control-Allow-Origin it is blocked with a CORS error.
# ---------------------------------------------------------------------------


async def test_cors_preflight_allows_vite_dev_origin(client):
    response = await client.options(
        "/api/learn",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )

    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"
