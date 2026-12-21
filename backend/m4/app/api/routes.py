"""T2 missing routes + T4 JWT authentication — POST /api/learn, GET /api/pr/{scan_id}, POST /api/complete (D2/D4/D11/D19)."""

import asyncio
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.kms.search_adapter import PgvectorAdapter
from app.models.curriculum_plan import CurriculumPlan
from app.models.review_issue import ReviewIssue
from app.pipeline.curator_agent import DeveloperProfile, GEMINI_TIMEOUT_SECONDS
from app.pipeline.learn_pipeline import generate_card
from shared.auth import get_current_user
from shared.db import get_session
from shared.harness import AgentHarness
from shared.trace import new_sub_trace

router = APIRouter(prefix="/api", tags=["learning"])

PR_NOT_FOUND_DETAIL = "제출된 PR이 없습니다. PR을 먼저 제출해 주세요."
PLAN_NOT_FOUND_DETAIL = "curriculum_plan을 찾을 수 없습니다."

# AgentHarness timeout long enough for generate_card()'s D26 retry loop (up to 3 rounds, with up to 2
# Gemini calls per round in curator_agent+build_card = GEMINI_TIMEOUT_SECONDS, Bug A)
GENERATE_CARD_TIMEOUT_SECONDS = GEMINI_TIMEOUT_SECONDS * 2 * 3

# severity is a TEXT column, so alphabetical order would give critical > high > low > medium
# → use CASE to assign numeric priorities and sort as critical, high, medium, low.
# D38 — created_at DESC is the primary sort, so this ranking is only a tiebreaker for rows with the same created_at.
_SEVERITY_RANK = case(
    (ReviewIssue.severity == "critical", 1),
    (ReviewIssue.severity == "high", 2),
    (ReviewIssue.severity == "medium", 3),
    (ReviewIssue.severity == "low", 4),
    else_=5,
)


class CompleteRequest(BaseModel):
    plan_id: uuid.UUID


def _parse_user_id(payload: dict) -> uuid.UUID:
    return uuid.UUID(payload["sub"])


# D19 — the "latest PR" is determined by review_issue.created_at (owned by m4, registered in the ORM).
# With pull_requests.submitted_at (owned by another module), a PR that was submitted but whose review
# is not finished, with 0 review_issue rows, could be picked as "latest", leaving 0 top3 issues.
async def _find_latest_pr_id(session: AsyncSession, user_id: uuid.UUID) -> uuid.UUID | None:
    result = await session.execute(
        select(ReviewIssue.pull_request_id)
        .where(ReviewIssue.user_id == user_id, ReviewIssue.pull_request_id.is_not(None))
        .order_by(ReviewIssue.created_at.desc())
        .limit(1)
    )
    row = result.first()
    return row[0] if row else None


async def _find_top3_issues(session: AsyncSession, pr_id: uuid.UUID) -> list[ReviewIssue]:
    result = await session.execute(
        select(ReviewIssue)
        .where(ReviewIssue.pull_request_id == pr_id)
        .order_by(ReviewIssue.created_at.desc(), _SEVERITY_RANK)
        .limit(3)
    )
    return list(result.scalars().all())


async def _find_existing_plans(session: AsyncSession, issue_ids: list[uuid.UUID]) -> list[CurriculumPlan]:
    if not issue_ids:
        return []
    result = await session.execute(select(CurriculumPlan).where(CurriculumPlan.issue_id.in_(issue_ids)))
    return list(result.scalars().all())


async def _create_pending_plans(session: AsyncSession, issues: list[ReviewIssue]) -> list[CurriculumPlan]:
    """ON CONFLICT DO NOTHING creates rows without an IntegrityError even on concurrent requests (handles the D5/T5 race condition).

    RETURNING returns only rows actually INSERTed, not rows skipped by a conflict —
    so an empty list means "lost to a concurrent request, nothing here was created by me",
    and the caller can use that signal to re-query and return the plans the concurrent request created.
    """
    if not issues:
        return []
    values = [{"id": uuid.uuid4(), "issue_id": issue.id, "status": "pending"} for issue in issues]
    stmt = (
        pg_insert(CurriculumPlan)
        .values(values)
        .on_conflict_do_nothing(index_elements=[CurriculumPlan.issue_id])
        .returning(CurriculumPlan)
    )
    result = await session.execute(stmt)
    plans = list(result.scalars().all())
    await session.commit()
    return plans


async def _count_user_mistakes(session: AsyncSession, *, user_id: uuid.UUID | None, keyword: str) -> int:
    """Cumulative number of review_issue rows this developer caused with the same keyword — mistake_count for the depth decision (D18)."""
    if user_id is None:
        return 0
    result = await session.execute(
        select(func.count())
        .select_from(ReviewIssue)
        .where(ReviewIssue.user_id == user_id, ReviewIssue.keyword == keyword)
    )
    return result.scalar_one()


async def _build_developer_profile(session: AsyncSession, user_id: uuid.UUID | None) -> DeveloperProfile:
    """Build the profile passed to curator_agent (D22) from this developer's review_issue history.

    past_mistakes: the 5 most recent keywords. weak_categories: sub_category values repeated 2 or more times.
    """
    if user_id is None:
        return {"weak_categories": [], "past_mistakes": []}
    result = await session.execute(
        select(ReviewIssue.keyword, ReviewIssue.sub_category)
        .where(ReviewIssue.user_id == user_id)
        .order_by(ReviewIssue.created_at.desc())
    )
    rows = result.all()
    past_mistakes = [keyword for keyword, _ in rows[:5]]
    category_counts: dict[str, int] = {}
    for _, sub_category in rows:
        if sub_category:
            category_counts[sub_category] = category_counts.get(sub_category, 0) + 1
    weak_categories = [category for category, count in category_counts.items() if count >= 2]
    return {"weak_categories": weak_categories, "past_mistakes": past_mistakes}


async def _run_card_generation(
    plan_issue_pairs: list[tuple[uuid.UUID, ReviewIssue]],
) -> None:
    """BackgroundTask — update the plan rows created in advance as pending with the generate_card results (D2: "respond 202 immediately, then generate asynchronously").

    generate_card() only returns a new CurriculumPlan instance and does not update the existing row
    (an already verified contract, so it is left unchanged), so the result fields are merged into the pending row and committed here.
    """
    from shared.config import get_settings
    from shared.db import create_engine_from_url, create_session_factory

    settings = get_settings()
    engine = create_engine_from_url(settings.database_url)
    session_factory = create_session_factory(engine)

    async def _generate_one(plan_id: uuid.UUID, issue: ReviewIssue) -> None:
        async with session_factory() as session:
            adapter = PgvectorAdapter(session)
            plan = await session.get(CurriculumPlan, plan_id)
            if plan is None:
                return
            try:
                plan.status = "running"
                await session.commit()

                mistake_count = await _count_user_mistakes(session, user_id=issue.user_id, keyword=issue.keyword)
                profile = await _build_developer_profile(session, issue.user_id)
                async with AgentHarness(
                    trace_id=new_sub_trace(f"pr_{issue.pull_request_id}", "generate_card"),
                    agent_name="generate_card",
                    db_session_factory=session_factory,
                    task_id=str(plan_id),
                    timeout=GENERATE_CARD_TIMEOUT_SECONDS,
                ) as harness:
                    generated = await harness.run(
                        generate_card,
                        issue,
                        adapter,
                        mistake_count=mistake_count,
                        profile=profile,
                    )
                plan.status = generated.status
                plan.llm_fallback = generated.llm_fallback
                plan.error_message = generated.error_message
                plan.card_content = generated.card_content
                plan.ragas_reason = generated.ragas_reason
                plan.curator_instruction = generated.curator_instruction
                plan.attempt_count = generated.attempt_count
                await session.commit()
            except Exception as exc:
                plan.status = "failed"
                plan.error_message = str(exc)
                await session.commit()

    await asyncio.gather(*[_generate_one(plan_id, issue) for plan_id, issue in plan_issue_pairs])
    await engine.dispose()


@router.post("/learn", status_code=status.HTTP_202_ACCEPTED)
async def post_learn(
    background_tasks: BackgroundTasks,
    payload: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """D2/D19 — pick the top 3 issues by severity from the user's latest PR and start generating learning cards."""
    user_id = _parse_user_id(payload)

    pr_id = await _find_latest_pr_id(session, user_id)
    if pr_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=PR_NOT_FOUND_DETAIL)

    issues = await _find_top3_issues(session, pr_id)
    issue_ids = [issue.id for issue in issues]
    existing_plans = await _find_existing_plans(session, issue_ids)

    if existing_plans:
        # D4 — a repeat request for the same PR returns the existing plans instead of creating new ones.
        # However, plans with status='failed' are set back to 'pending' and their review_issue is passed again
        # to retrigger card generation — a failure record must not block retries forever.
        failed_plans = [plan for plan in existing_plans if plan.status == "failed"]
        if failed_plans:
            issues_by_id = {issue.id: issue for issue in issues}
            for plan in failed_plans:
                plan.status = "pending"
                plan.error_message = None
            await session.commit()
            background_tasks.add_task(
                _run_card_generation,
                [(plan.id, issues_by_id[plan.issue_id]) for plan in failed_plans],
            )

        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"scan_id": str(pr_id), "plan_ids": [str(plan.id) for plan in existing_plans]},
        )

    plans = await _create_pending_plans(session, issues)
    if not plans:
        # D5/T5 race condition — a concurrent request created the rows between the lookup and the INSERT.
        # ON CONFLICT DO NOTHING returns an empty list without an error, so re-query the plans created by
        # the winner and return them as-is (card generation is not triggered twice).
        plans = await _find_existing_plans(session, issue_ids)
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={"scan_id": str(pr_id), "plan_ids": [str(plan.id) for plan in plans]},
        )

    background_tasks.add_task(_run_card_generation, list(zip((plan.id for plan in plans), issues)))

    return {"scan_id": pr_id, "plan_ids": [plan.id for plan in plans]}


async def _load_issues_with_plans(
    session: AsyncSession, scan_id: uuid.UUID
) -> list[tuple[ReviewIssue, CurriculumPlan]]:
    result = await session.execute(
        select(ReviewIssue, CurriculumPlan)
        .join(CurriculumPlan, CurriculumPlan.issue_id == ReviewIssue.id)
        .where(ReviewIssue.pull_request_id == scan_id)
        .order_by(ReviewIssue.created_at.desc(), _SEVERITY_RANK)
    )
    return [(issue, plan) for issue, plan in result.all()]


def _plan_json(plan: CurriculumPlan | None) -> dict | None:
    if plan is None:
        return None
    return {
        "id": str(plan.id),
        "status": plan.status,
        "llm_fallback": plan.llm_fallback,
        "error_message": plan.error_message,
        "card_content": plan.card_content,
        "ragas_reason": plan.ragas_reason,
        "attempt_count": plan.attempt_count,
        "curator_instruction": plan.curator_instruction,
    }


@router.get("/pr/{scan_id}")
async def get_pr(
    scan_id: uuid.UUID,
    payload: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """D2 — return issues together with learning card progress by scan_id (=pull_requests.id) (polled by the frontend)."""
    rows = await _load_issues_with_plans(session, scan_id)
    return {
        "issues": [
            {
                "id": str(issue.id),
                "keyword": issue.keyword,
                "severity": issue.severity,
                "plan": _plan_json(plan),
            }
            for issue, plan in rows
        ]
    }


async def _mark_plan_completed(session: AsyncSession, plan_id: uuid.UUID) -> CurriculumPlan | None:
    """D11 — record when the card was studied. If already recorded, return it as-is (idempotent, handles duplicate calls)."""
    plan = await session.get(CurriculumPlan, plan_id)
    if plan is None:
        return None
    if plan.completed_at is None:
        plan.completed_at = datetime.now(UTC).replace(tzinfo=None)
        await session.commit()
        await session.refresh(plan)
    return plan


@router.post("/complete")
async def post_complete(
    body: CompleteRequest,
    payload: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    """D11 — endpoint that records learning completion, called when the learning card page opens."""
    plan = await _mark_plan_completed(session, body.plan_id)
    if plan is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=PLAN_NOT_FOUND_DETAIL)
    return {"id": str(plan.id), "completed_at": plan.completed_at}
