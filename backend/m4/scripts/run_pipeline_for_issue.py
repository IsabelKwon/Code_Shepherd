"""Script to run the T2 pipeline manually — fetches one real review_issue from Cloud SQL and
checks the flow end-to-end: RAG search + card generation, through to saving in curriculum_plan.

The unit tests (tests/test_pipeline.py) are mock-based, so they never touch the real Cloud SQL/Ollama/Gemini.
This script is for running the pipeline once by hand to confirm it also works in a real environment.

Prerequisites:
  - Ollama running locally + the bge-m3 model (called by embed_query)
  - GEMINI_API_KEY set in .env (build_card calls Gemini)
  - Cloud SQL connection settings (DB_HOST/DB_NAME/DB_USER/DB_PASSWORD etc. in .env)

Usage:
  python scripts/run_pipeline_for_issue.py                     # run with the most recent review_issue
  python scripts/run_pipeline_for_issue.py <review_issue_id>   # run with a specific issue UUID
"""

import asyncio
import json
import sys
import uuid
from pathlib import Path  # Needed to compute the root .env path from the m4 script

# For m4 scripts only: prevents the UnicodeEncodeError raised when the Windows console (cp1252) cannot print Korean/special characters (same pattern as embed_kms_docs.py)
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

from dotenv import load_dotenv  # Needed so the m4 script can load the shared .env directly (same pattern as embed_kms_docs.py)
from sqlalchemy import select

# For m4 scripts only: states the path explicitly so the root .env (shared settings such as DB_HOST) is found even when cwd is backend/m4
load_dotenv(Path(__file__).resolve().parents[3] / ".env")

from app.kms.search_adapter import PgvectorAdapter
from app.models.review_issue import ReviewIssue
from app.pipeline.learn_pipeline import generate_card
from shared.config import get_settings
from shared.db import create_engine_from_url, create_session_factory


async def _load_issue(session, issue_id: uuid.UUID | None) -> ReviewIssue | None:
    if issue_id is not None:
        return await session.get(ReviewIssue, issue_id)
    result = await session.execute(
        select(ReviewIssue).order_by(ReviewIssue.created_at.desc()).limit(1)
    )
    return result.scalars().first()


async def main(issue_id: uuid.UUID | None) -> None:
    settings = get_settings()
    engine = create_engine_from_url(settings.database_url)
    session_factory = create_session_factory(engine)

    async with session_factory() as session:
        issue = await _load_issue(session, issue_id)
        if issue is None:
            print("No review_issue found — check that Cloud SQL contains mock data.")
            await engine.dispose()
            return

        print(f"[1/3] review_issue loaded — id={issue.id} keyword={issue.keyword} severity={issue.severity}")

        adapter = PgvectorAdapter(session)
        plan = await generate_card(issue, adapter)
        print(f"[2/3] generate_card done — status={plan.status} llm_fallback={plan.llm_fallback}")

        session.add(plan)
        await session.commit()
        await session.refresh(plan)
        print(f"[3/3] curriculum_plan saved — plan_id={plan.id}")

        print("\n--- Result ---")
        print(f"status:        {plan.status}")
        print(f"llm_fallback:  {plan.llm_fallback}")
        print(f"error_message: {plan.error_message}")
        if plan.card_content:
            print("card_content:")
            print(json.dumps(plan.card_content, ensure_ascii=False, indent=2))

    await engine.dispose()


if __name__ == "__main__":
    raw_id = sys.argv[1] if len(sys.argv) > 1 else None
    parsed_id = uuid.UUID(raw_id) if raw_id else None
    asyncio.run(main(parsed_id))
