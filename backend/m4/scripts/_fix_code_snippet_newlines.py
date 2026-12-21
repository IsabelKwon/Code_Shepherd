"""[Can be deleted — mock data only] One-off data correction script.

Replaces literal backslash+n (\\n) that got into review_issue.code_snippet through manual SQL INSERTs
with real newline characters (found during T3 E2E verification, D34: "coding agent not connected → direct INSERT").

Once the coding agent is connected and JSON data starts arriving normally through POST /api/ingest,
this problem no longer occurs (JSON parsing decodes \\n into real newlines automatically)
— when there is no longer any need to fill review_issue with manual SQL INSERTs,
this whole script can be deleted.

Note: the raw SQL UPDATE workaround below (or a similar pattern) is not specific to this script but
a structural issue of the review_issue table itself, so it must be tracked separately even if this file is deleted
(see the comments in the body for details).
"""

import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

from sqlalchemy import select, text

from app.models.review_issue import ReviewIssue
from shared.config import get_settings
from shared.db import create_engine_from_url, create_session_factory

# [Can be deleted — mock data only] Corruption pattern specific to manual SQL INSERTs. Does not occur with normal JSON ingest
LITERAL_BACKSLASH_N = chr(92) + "n"


async def main():
    settings = get_settings()
    engine = create_engine_from_url(settings.database_url)
    sf = create_session_factory(engine)
    async with sf() as session:
        result = await session.execute(select(ReviewIssue).where(ReviewIssue.code_snippet.is_not(None)))
        issues = result.scalars().all()
        fixed = 0
        for issue in issues:
            if LITERAL_BACKSLASH_N in issue.code_snippet:
                # [Keep — structural issue, unrelated to mock data] review_issue.pull_request_id/user_id reference
                # tables m4 does not own (pull_requests/users, not registered in m4 Base.metadata) as FKs,
                # so ORM session.add()/flush raises NoReferencedTableError (table sort failure).
                # When POST /api/ingest is implemented, INSERTing review_issue through the ORM will fail the same way, so
                # it will also need raw SQL (parameter binding) or a fix to the FK mapping — even if this script is deleted,
                # this issue must be tracked separately.
                await session.execute(
                    text("UPDATE review_issue SET code_snippet = :snippet WHERE id = :id"),
                    {"snippet": issue.code_snippet.replace(LITERAL_BACKSLASH_N, "\n"), "id": issue.id},
                )
                fixed += 1
                print(f"[fix] {issue.id} ({issue.keyword})")
        await session.commit()
        print(f"\nReplaced {fixed} of {len(issues)} issues")
    await engine.dispose()


asyncio.run(main())
