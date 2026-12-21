"""RAG search adapter — SearchAdapter interface (D33) + embed_query + search text builders (Section 5)."""

import json
import os
from abc import ABC, abstractmethod

import httpx
from langsmith import traceable
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.review_issue import ReviewIssue


def build_search1_text(issue: ReviewIssue) -> str:
    """Search 1 — keyword + sub_category + code_context → for searching security_guide (concept explanations)."""
    parts = []
    if issue.keyword:
        parts.append(f"keyword: {issue.keyword}")
    if issue.sub_category:
        parts.append(f"sub_category: {issue.sub_category}")
    if issue.code_context:
        parts.append(f"code_context: {issue.code_context}")
    return " ".join(parts)


def build_search2_text(issue: ReviewIssue) -> str:
    """Search 2 — keyword + sub_category + code_snippet (if any) + language/framework/version → for searching coding_convention."""
    parts = []
    if issue.keyword:
        parts.append(f"keyword: {issue.keyword}")
    if issue.sub_category:
        parts.append(f"sub_category: {issue.sub_category}")
    if issue.code_snippet:
        parts.append(f"code_snippet: {issue.code_snippet[:300]}")
    if issue.programming_language:
        parts.append(f"language: {issue.programming_language}")
    if issue.framework:
        parts.append(f"framework: {issue.framework}")
    if issue.framework_version:
        parts.append(f"version: {issue.framework_version}")
    return " ".join(parts)


def build_search3_text(issue: ReviewIssue) -> str:
    """Search 3 — keyword + sub_category + language/framework/version + code_snippet (if any) → for searching learning_resource."""
    parts = []
    if issue.keyword:
        parts.append(f"keyword: {issue.keyword}")
    if issue.sub_category:
        parts.append(f"sub_category: {issue.sub_category}")
    if issue.programming_language:
        parts.append(f"language: {issue.programming_language}")
    if issue.framework:
        parts.append(f"framework: {issue.framework}")
    if issue.framework_version:
        parts.append(f"version: {issue.framework_version}")
    if issue.code_snippet:
        parts.append(f"code_snippet: {issue.code_snippet[:300]}")
    return " ".join(parts)


async def embed_query(query_text: str) -> list[float]:
    """bge-m3 (Ollama) query embedding — 1024 dimensions. Must use the same model as the KMS document embeddings (scripts/embed_kms_docs.py)."""
    base_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
    model = os.environ.get("OLLAMA_EMBEDDING_MODEL", "bge-m3")
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{base_url}/api/embeddings",
            json={"model": model, "prompt": query_text},
        )
        response.raise_for_status()
        return response.json()["embedding"]


class SearchAdapter(ABC):
    """RAG search backend interface (D33). Phase 1: PgvectorAdapter; can later be replaced with FTS/Hybrid (no pipeline code changes)."""

    @abstractmethod
    async def search(self, embedding: list[float], category: str | None = None, limit: int = 3) -> list[dict]:
        ...


class PgvectorAdapter(SearchAdapter):
    """Cosine similarity search on the chunk_embeddings table + metadata.category JSONB filter (Phase 1 implementation of D33)."""

    def __init__(self, session: AsyncSession):
        self._session = session

    async def search(self, embedding: list[float], category: str | None = None, limit: int = 2) -> list[dict]:
        if not embedding:
            return []
        vector_literal = "[" + ",".join(str(v) for v in embedding) + "]"
        params: dict = {"embedding": vector_literal, "limit": limit}
        category_clause = ""
        if category:
            category_clause = "WHERE ce.metadata @> CAST(:category_filter AS JSONB)"
            params["category_filter"] = json.dumps({"category": category})

        stmt = text(
            f"""
            SELECT ce.content, ce.metadata, parent.content AS parent_content,
                   1 - (ce.embedding <=> CAST(:embedding AS vector)) AS similarity
            FROM chunk_embeddings ce
            LEFT JOIN chunks c ON c.chunk_id = ce.chunk_id
            LEFT JOIN chunks parent ON parent.chunk_id = c.parent_chunk_id
            {category_clause}
            ORDER BY ce.embedding <=> CAST(:embedding AS vector)
            LIMIT :limit
            """
        )
        result = await self._session.execute(stmt, params)
        return [dict(row) for row in result.mappings().all()]


@traceable(run_type="retriever", name="rag_search")
async def rag_search(adapter: SearchAdapter, embedding: list[float], category: str) -> list[dict] | None:
    """D15 — if a search with the category filter returns fewer than 2 results, remove the filter and retry once.

    If the retry is also empty, return None as the signal for the fallback where the LLM generates the content itself.
    """
    results = await adapter.search(embedding, category=category)
    if len(results) < 2:
        results = await adapter.search(embedding, category=None)
    return results or None
