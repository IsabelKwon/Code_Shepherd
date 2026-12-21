"""[Temporary check — delete when no longer needed] Calls only the RAG search step
to see directly which KMS document chunks were found (content/similarity/source).

generate_card() uses the search results only to generate the card and does not save them,
so to judge "whether the search works well/needs improvement", the search step has to be
checked separately like this.

[When it can be deleted] Once T17 (AgentHarness/LangSmith integration, BACKEND_SPEC.md) is done,
the documents, similarities and prompts of every generate_card() call are recorded permanently and
automatically in LangSmith traces, so there is no need to run this script
and check by eye each time — this whole file can then be deleted.
"""

import asyncio
import sys
import uuid
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

from sqlalchemy import select

from app.kms.search_adapter import (
    PgvectorAdapter,
    build_search1_text,
    build_search2_text,
    build_search3_text,
    embed_query,
    rag_search,
)
from app.models.review_issue import ReviewIssue
from shared.config import get_settings
from shared.db import create_engine_from_url, create_session_factory

CATEGORIES = [
    ("security_guide", build_search1_text),
    ("coding_convention", build_search2_text),
    ("learning_resource", build_search3_text),
]


def _print_docs(label: str, query_text: str, docs: list[dict] | None) -> None:
    print(f"\n--- [{label}] search query text ---")
    print(query_text)
    print(f"--- [{label}] search results: {0 if docs is None else len(docs)} ---")
    if not docs:
        print("  (none → llm_fallback candidate)")
        return
    for i, doc in enumerate(docs, 1):
        print(f"  [{i}] similarity={doc.get('similarity'):.4f}  metadata={doc.get('metadata')}")
        print(f"      content: {doc.get('content', '')[:120]}...")


async def main(issue_id: uuid.UUID | None) -> None:
    settings = get_settings()
    engine = create_engine_from_url(settings.database_url)
    sf = create_session_factory(engine)

    async with sf() as session:
        if issue_id is not None:
            issue = await session.get(ReviewIssue, issue_id)
        else:
            result = await session.execute(select(ReviewIssue).order_by(ReviewIssue.created_at.desc()).limit(1))
            issue = result.scalars().first()

        if issue is None:
            print("No review_issue found.")
            await engine.dispose()
            return

        print(f"issue: id={issue.id} keyword={issue.keyword} severity={issue.severity}")
        adapter = PgvectorAdapter(session)

        for category, build_text in CATEGORIES:
            query_text = build_text(issue)
            embedding = await embed_query(query_text)
            docs = await rag_search(adapter, embedding, category=category)
            _print_docs(category, query_text, docs)

    await engine.dispose()


if __name__ == "__main__":
    raw_id = sys.argv[1] if len(sys.argv) > 1 else None
    parsed_id = uuid.UUID(raw_id) if raw_id else None
    asyncio.run(main(parsed_id))
