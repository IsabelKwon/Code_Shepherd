"""
KMS internal knowledge chatbot — RAG pipeline (SQLAlchemy async version)

POST /chat : embed question → classify intent → query multiple storages → generate LLM answer

Environment variables:
    OLLAMA_BASE_URL        (default: http://localhost:11434)
    OLLAMA_EMBEDDING_MODEL (default: bge-m3)
    GOOGLE_API_KEY         (required — production)
    CHAT_LLM_MODEL         (default: gemini-2.5-flash)
    USE_MOCK_LLM           (default: true — use the Mock LLM)
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from dataclasses import dataclass, field

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends
from langchain_google_genai import ChatGoogleGenerativeAI
from app.dependencies import get_current_kms_user
from pydantic import BaseModel, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

_OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
_EMBEDDING_MODEL = os.getenv("OLLAMA_EMBEDDING_MODEL", "bge-m3")
_LLM_MODEL = os.getenv("CHAT_LLM_MODEL", "gemini-2.5-flash")
_USE_MOCK_LLM = os.getenv("USE_MOCK_LLM", "true").lower() == "true"

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["Chat"])

# Injected in lifespan
_db_session_factory: async_sessionmaker[AsyncSession] | None = None
_storage = None


def _get_session_factory() -> async_sessionmaker[AsyncSession]:
    if _db_session_factory is None:
        raise RuntimeError("The DB session factory is not initialized. Check the lifespan.")
    return _db_session_factory


def _get_storage():
    if _storage is None:
        from app.storage import get_storage
        return get_storage()
    return _storage


# ---------------------------------------------------------------------------
# Request/response models
# ---------------------------------------------------------------------------

class ChatRequest(BaseModel):
    question: str
    top_k: int = 5

    @field_validator("question")
    @classmethod
    def question_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("The question is empty.")
        return v


class ChatSource(BaseModel):
    chunk_id: str
    content: str
    score: float
    doc_title: str | None = None
    source_type: str = "pgvector"
    page_image_path: str | None = None
    doc_id: str | None = None


class ChatResponse(BaseModel):
    question: str
    answer: str
    sources: list[ChatSource]
    model: str
    intent: str = "semantic"
    storages: list[str] = ["pgvector"]


# ---------------------------------------------------------------------------
# Intent Classification
# ---------------------------------------------------------------------------

@dataclass
class IntentResult:
    intent: str
    storages: list[str] = field(default_factory=list)
    query_hint: str = ""


_INTENT_SYSTEM_PROMPT = """\
당신은 사내 지식 검색 시스템의 쿼리 라우터입니다.
사용자 질문을 분석해 아래 JSON 형식으로만 응답하세요. 다른 텍스트 금지.

intent 선택 기준:
- semantic:    의미 검색 ("설명해줘", "방법", "가이드", "어떻게")
- structured:  통계/목록 ("몇 개", "목록", "최근", "어떤 파일")
- graph:       관계/연결 ("관련된", "연관", "연결", "개념들")
- file:        파일 직접 조회 ("파일 내용", "원본", "보여줘" + 파일명)

storages: intent에 맞는 DB 목록 (pgvector/postgresql/neo4j/gcs)

{"intent":"<intent>","storages":["<db>"],"query_hint":"<SQL 힌트 또는 키워드>"}"""

_INTENT_MOCK = IntentResult(intent="semantic", storages=["pgvector"], query_hint="")


async def call_gemini_with_retry(messages):  # type: ignore[empty-body]
    """Gemini call — monkeypatched in tests."""
    from langchain_google_genai import ChatGoogleGenerativeAI
    llm = ChatGoogleGenerativeAI(
        model=_LLM_MODEL,
        temperature=0,
        google_api_key=os.getenv("GOOGLE_API_KEY"),
    )
    return await llm.ainvoke(messages)


async def _classify_intent(question: str) -> IntentResult:
    """Classify the question's intent and target Storage with Gemini."""
    if _USE_MOCK_LLM:
        return _INTENT_MOCK

    from langchain_core.messages import HumanMessage, SystemMessage
    try:
        response = await call_gemini_with_retry([
            SystemMessage(content=_INTENT_SYSTEM_PROMPT),
            HumanMessage(content=question),
        ])
        raw = response.content.strip()
        if raw.startswith("```"):
            raw = raw.split("```")[1].lstrip("json").strip()
        data = json.loads(raw)
        return IntentResult(
            intent=data.get("intent", "semantic"),
            storages=data.get("storages", ["pgvector"]),
            query_hint=data.get("query_hint", ""),
        )
    except Exception:
        logger.warning("Intent classification failed — falling back to semantic")
        return IntentResult(intent="semantic", storages=["pgvector"], query_hint="")


# ---------------------------------------------------------------------------
# SQL security validation
# ---------------------------------------------------------------------------

_SQL_ALLOWED_TABLES = frozenset({"documents", "chunks", "agent_traces"})


def _validate_sql_v2(sql: str) -> bool:
    """SQL validation based on the sqlglot AST — blocks UNION/stacked query/unauthorized table.

    Allowed when:
    - A single SELECT statement (blocks semicolon stacked queries)
    - LIMIT is present
    - Accessed tables are all in _SQL_ALLOWED_TABLES
    - No UNION (a Union node is not a Select → blocked automatically by the isinstance check)
    """
    import sqlglot
    from sqlglot import exp

    sql = sql.strip()
    if not sql:
        return False

    try:
        statements = sqlglot.parse(sql, dialect="postgres")
    except sqlglot.errors.SqlglotError:
        # Block every sqlglot exception, such as ParseError + TokenError
        return False

    if len(statements) != 1:
        return False

    stmt = statements[0]
    if stmt is None:
        return False

    if not isinstance(stmt, exp.Select):
        return False

    # Block data-modifying nodes — defends against the bypass
    # WITH x AS (DELETE/UPDATE/INSERT ...) SELECT ... that disguises a CTE name as an allowed table name
    if next(stmt.find_all(exp.Insert, exp.Update, exp.Delete), None) is not None:
        return False

    if stmt.args.get("limit") is None:
        return False

    tables = list(stmt.find_all(exp.Table))
    if not tables:
        return False

    for table in tables:
        if table.name.lower() not in _SQL_ALLOWED_TABLES:
            return False

    return True


# ---------------------------------------------------------------------------
# Per-storage query helpers
# ---------------------------------------------------------------------------

async def _query_pgvector(
    question: str,
    session_factory: async_sessionmaker[AsyncSession],
    top_k: int = 5,
    user_team: str | None = None,
    user_id: str | None = None,
) -> list[dict]:
    """Embed the question and return the top k by cosine similarity from chunk_embeddings.

    Checks the model_name stored in chunk_embeddings to match the query embedding model.
    If models are mixed, embeds with each model, UNIONs, and re-sorts for top_k.
    Applies a document permission filter when user_team / user_id is provided.
    """
    async with session_factory() as session:
        model_rows = await session.execute(
            text("SELECT DISTINCT model_name FROM chunk_embeddings WHERE model_name IS NOT NULL")
        )
        stored_models: list[str] = [r[0] for r in model_rows.fetchall()]

    if not stored_models:
        stored_models = [_EMBEDDING_MODEL]

    openai_model_prefix = "text-embedding"
    all_results: list[dict] = []

    for model_name in stored_models:
        if model_name.startswith(openai_model_prefix):
            embedding = await _embed_question_openai(question, model_name)
        else:
            embedding = await _embed_question_ollama(question, model_name)

        embedding_str = json.dumps(embedding)

        async with session_factory() as session:
            result = await session.execute(
                text("""
                    SELECT
                        ce.chunk_id::text,
                        ce.content,
                        1 - (ce.embedding <=> CAST(:embedding AS vector)) AS score,
                        ce.metadata->>'doc_title' AS doc_title,
                        ce.metadata,
                        d.doc_id::text AS doc_id
                    FROM chunk_embeddings ce
                    INNER JOIN chunks c ON ce.chunk_id = c.chunk_id
                    INNER JOIN documents d ON c.doc_id = d.doc_id
                    WHERE ce.model_name = :model_name
                      AND d.upload_status IN ('stored', 'stored_partial')
                      AND (
                          d.permission_level = 'public'
                          OR (:user_team IS NOT NULL AND d.department_id = :user_team)
                          OR (:user_id IS NOT NULL AND d.user_id = :user_id)
                      )
                    ORDER BY ce.embedding <=> CAST(:embedding AS vector)
                    LIMIT :top_k
                """),
                {
                    "embedding": embedding_str,
                    "top_k": top_k,
                    "model_name": model_name,
                    "user_team": user_team,
                    "user_id": user_id,
                },
            )
            rows = result.mappings().fetchall()

        for r in rows:
            all_results.append({
                "chunk_id": r["chunk_id"],
                "content": r["content"],
                "score": float(r["score"]),
                "doc_title": r["doc_title"],
                "source_type": "pgvector",
                "metadata": r["metadata"] if isinstance(r.get("metadata"), dict) else {},
                "doc_id": r.get("doc_id"),
            })

    # When several models are mixed, re-sort by descending score and return top_k
    all_results.sort(key=lambda x: x["score"], reverse=True)
    return all_results[:top_k]


async def _embed_question_ollama(question: str, model: str | None = None) -> list[float]:
    """Embed the question with Ollama (uses the environment variable default if model is not given)."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            f"{_OLLAMA_BASE_URL}/api/embeddings",
            json={"model": model or _EMBEDDING_MODEL, "prompt": question},
        )
        response.raise_for_status()
        return response.json()["embedding"]


async def _embed_question_openai(question: str, model: str) -> list[float]:
    """Embed the question with OpenAI (same dimensions as at storage time)."""
    from openai import AsyncOpenAI
    pgvector_dim = int(os.getenv("PGVECTOR_DIMENSION", "1024"))
    client = AsyncOpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    response = await client.embeddings.create(
        model=model,
        input=question,
        dimensions=pgvector_dim,
    )
    return response.data[0].embedding


async def _embed_question(question: str) -> list[float]:
    """Backward-compatible wrapper — defaults to bge-m3."""
    return await _embed_question_ollama(question)


_POSTGRESQL_SCHEMA_HINT = """\
테이블: documents (doc_id UUID, title TEXT, file_type TEXT, upload_status TEXT, created_at TIMESTAMP)
테이블: chunks (chunk_id UUID, doc_id UUID, content TEXT, chunk_type TEXT)
테이블: chunk_embeddings (chunk_id UUID, content TEXT, metadata JSONB)"""

_TEXT_TO_SQL_SYSTEM_PROMPT = """\
당신은 PostgreSQL 전문가입니다.
사용자 질문을 아래 스키마 기반으로 SELECT 쿼리 하나로만 변환하세요.
LIMIT를 반드시 포함하고, SELECT 이외의 명령(INSERT/UPDATE/DELETE/DROP 등)은 절대 사용하지 마세요.
쿼리만 출력하고 다른 텍스트는 출력하지 마세요.

{schema}"""


async def _generate_sql(question: str, schema_hint: str = "") -> str:
    """Convert a natural language question to a PostgreSQL SELECT query with Gemini."""
    if _USE_MOCK_LLM:
        return "SELECT title, file_type, upload_status FROM documents LIMIT 10"

    from langchain_google_genai import ChatGoogleGenerativeAI
    from langchain_core.messages import HumanMessage, SystemMessage

    llm = ChatGoogleGenerativeAI(
        model=_LLM_MODEL,
        temperature=0,
        google_api_key=os.getenv("GOOGLE_API_KEY"),
    )
    schema = schema_hint or _POSTGRESQL_SCHEMA_HINT
    messages = [
        SystemMessage(content=_TEXT_TO_SQL_SYSTEM_PROMPT.format(schema=schema)),
        HumanMessage(content=question),
    ]
    try:
        response = await llm.ainvoke(messages)
        sql = response.content.strip()
        if sql.startswith("```"):
            sql = sql.split("```")[1].lstrip("sql").strip()
        return sql
    except Exception:
        logger.warning("Text-to-SQL generation failed — returning the default query")
        return "SELECT title FROM documents LIMIT 5"


async def _query_postgresql(
    question: str,
    session_factory: async_sessionmaker[AsyncSession],
    schema_hint: str = "",
) -> list[dict]:
    """Validate the query generated by Text-to-SQL, then run it in PostgreSQL."""
    sql = await _generate_sql(question, schema_hint)
    if not _validate_sql_v2(sql):
        logger.warning(f"_validate_sql_v2 failed — query blocked: {sql[:80]}")
        return []

    async with session_factory() as session:
        result = await session.execute(text(sql))
        rows = result.mappings().fetchall()

    return [
        {**dict(row), "source_type": "postgresql"}
        for row in rows
    ]


_GCS_BUCKET = os.getenv("GCS_BUCKET", "tasklink-kms-storage-dev")


async def _fetch_gcs_markdown(file_name: str) -> str:
    """Read a Markdown file from GCS and return it as a string."""
    try:
        from google.cloud import storage as gcs_storage  # type: ignore
    except ImportError:
        logger.warning("google-cloud-storage not installed — skipping the GCS lookup.")
        return ""

    client = gcs_storage.Client()
    bucket = client.bucket(_GCS_BUCKET)
    blob = bucket.blob(file_name)
    return blob.download_as_text(encoding="utf-8")


async def _query_gcs(question: str) -> list[dict]:
    """Extract the file name from the question, fetch the GCS Markdown and summarize it with Gemini."""
    import re
    file_match = re.search(r"[\w가-힣]+\.md", question)
    file_name = file_match.group(0) if file_match else f"{question.split()[0]}.md"

    try:
        content = await _fetch_gcs_markdown(file_name)
    except Exception as e:
        logger.warning(f"GCS fetch failed: {e}")
        return []

    if not content.strip():
        return []

    summary = await _generate_answer(question, content)
    return [
        {
            "chunk_id": file_name,
            "content": summary,
            "score": 1.0,
            "doc_title": file_name,
            "source_type": "gcs",
        }
    ]


_NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
_NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
_NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")

_CYPHER_RELATED_ENTITIES = """\
MATCH (e:Entity)<-[:MENTIONS]-(c:Chunk)
WHERE toLower(e.name) CONTAINS toLower($keyword)
RETURN e.name AS entity, c.content AS chunk, 'MENTIONS' AS relation
LIMIT 10"""


async def _run_cypher(cypher: str, params: dict | None = None) -> list[dict]:
    """Run Cypher with the Neo4j driver and return the result as a list of dicts."""
    try:
        from neo4j import AsyncGraphDatabase
    except ImportError:
        logger.warning("neo4j package not installed — skipping the Neo4j lookup.")
        return []

    driver = AsyncGraphDatabase.driver(
        _NEO4J_URI, auth=(_NEO4J_USER, _NEO4J_PASSWORD)
    )
    try:
        async with driver.session() as neo4j_session:
            result = await neo4j_session.run(cypher, parameters=params or {})
            return [dict(record) async for record in result]
    finally:
        await driver.close()


async def _query_neo4j(question: str) -> list[dict]:
    """Query the Neo4j Entity-Chunk relationship graph with keywords from the question."""
    keyword = question.split()[0] if question.split() else question
    try:
        records = await _run_cypher(_CYPHER_RELATED_ENTITIES, {"keyword": keyword})
    except Exception as e:
        logger.warning(f"Neo4j lookup failed: {e}")
        return []

    return [
        {**record, "source_type": "neo4j"}
        for record in records
    ]


# ---------------------------------------------------------------------------
# C-1: GCS image loader
# ---------------------------------------------------------------------------

async def _load_page_image(path: str | None) -> bytes | None:
    """Load image bytes from GCS by page_image_path. None on failure."""
    if not path:
        return None
    try:
        storage = _get_storage()
        return await storage.load(path)
    except Exception:
        logger.warning(f"Failed to load page image: {path}")
        return None


# ---------------------------------------------------------------------------
# C-2: collect images from chunks (deduplicated)
# ---------------------------------------------------------------------------

async def _collect_page_images(chunks: list[dict]) -> list[bytes]:
    """Collect page_image_path from the chunk list, deduplicate, and load the images in parallel."""
    seen: set[str] = set()
    paths: list[str] = []
    for chunk in chunks:
        path = (chunk.get("metadata") or {}).get("page_image_path")
        if path and path not in seen:
            seen.add(path)
            paths.append(path)
    if not paths:
        return []
    results = await asyncio.gather(*[_load_page_image(p) for p in paths])
    return [img for img in results if img is not None]


# ---------------------------------------------------------------------------
# C-3: generate Gemini multimodal answers
# ---------------------------------------------------------------------------

async def _generate_answer(
    question: str,
    context: str,
    page_images: list[bytes] = [],
) -> str:
    """Generate a RAG answer with Gemini 2.5 Flash. Returns a Mock if USE_MOCK_LLM=true."""
    if _USE_MOCK_LLM:
        if context.strip():
            return f"[Mock 답변] 질문 '{question}'에 대한 컨텍스트를 찾았습니다."
        return f"[Mock 답변] 질문 '{question}'에 대한 관련 정보를 찾지 못했습니다."

    from langchain_core.messages import HumanMessage, SystemMessage

    llm = ChatGoogleGenerativeAI(
        model=_LLM_MODEL,
        temperature=0,
        google_api_key=os.getenv("GOOGLE_API_KEY"),
    )
    system_prompt = (
        "당신은 사내 지식 베이스를 활용하는 AI 어시스턴트입니다. "
        "아래 제공된 컨텍스트를 바탕으로 질문에 한국어로 정확하게 답변하세요. "
        "컨텍스트에 없는 내용은 모른다고 말하세요."
    )
    text_part = (
        f"[컨텍스트]\n{context}\n\n[질문]\n{question}"
        if context.strip()
        else question
    )

    if page_images:
        # Multimodal: build a list of text + image parts
        content_parts: list = [{"type": "text", "text": text_part}]
        for img_bytes in page_images:
            b64 = base64.b64encode(img_bytes).decode("utf-8")
            content_parts.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/png;base64,{b64}"},
            })
        messages = [SystemMessage(content=system_prompt), HumanMessage(content=content_parts)]
    else:
        messages = [SystemMessage(content=system_prompt), HumanMessage(content=text_part)]

    response = await llm.ainvoke(messages)
    return response.content


# ---------------------------------------------------------------------------
# RAG reference logging (fire-and-forget)
# ---------------------------------------------------------------------------

async def _log_rag_references(
    sources: list[ChatSource],
    team_id: str,
) -> None:
    """Record references in the rag_references table, for pgvector sources only.
    Runs in BackgroundTasks, so a failure does not affect the chat response.
    """
    pgvector_sources = [s for s in sources if s.source_type == "pgvector" and s.doc_id]
    if not pgvector_sources:
        return
    try:
        session_factory = _get_session_factory()
        async with session_factory() as session:
            for src in pgvector_sources:
                await session.execute(
                    text("""
                        INSERT INTO rag_references (doc_id, chunk_id, team_id, queried_at)
                        VALUES (
                            CAST(:doc_id AS uuid),
                            CAST(:chunk_id AS uuid),
                            :team_id,
                            NOW()
                        )
                    """),
                    {
                        "doc_id": src.doc_id,
                        "chunk_id": src.chunk_id,
                        "team_id": team_id,
                    },
                )
            await session.commit()
    except Exception as e:
        logger.warning(f"Failed to log RAG references (ignored): {e}")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_kms_user),
) -> ChatResponse:
    """
    Multi-storage RAG chatbot endpoint.

    1. Intent Classifier → decide intent / storages
    2. Query pgVector / PostgreSQL / Neo4j / GCS according to storages
    3. Generate the LLM answer with the search results as context
    4. Return answer + sources + intent + storages
    """
    session_factory = _get_session_factory()

    intent_result = await _classify_intent(request.question)
    storages = intent_result.storages or ["pgvector"]

    raw_chunks: list[dict] = []
    for storage in storages:
        if storage == "pgvector":
            results = await _query_pgvector(
                request.question,
                session_factory,
                top_k=request.top_k,
                user_team=current_user["team"],
                user_id=current_user["user_id"],
            )
        elif storage == "postgresql":
            results = await _query_postgresql(request.question, session_factory)
        elif storage == "neo4j":
            results = await _query_neo4j(request.question)
        elif storage == "gcs":
            results = await _query_gcs(request.question)
        else:
            results = await _query_pgvector(
                request.question,
                session_factory,
                top_k=request.top_k,
                user_team=current_user["team"],
                user_id=current_user["user_id"],
            )
        raw_chunks.extend(results)

    context = "\n\n".join(
        f"[{c.get('doc_title') or '출처 미상'}]\n{c.get('content', '')}"
        for c in raw_chunks
    )
    page_images = await _collect_page_images(raw_chunks)
    answer = await _generate_answer(request.question, context, page_images=page_images)

    sources = [
        ChatSource(
            chunk_id=c.get("chunk_id", ""),
            content=c.get("content", ""),
            score=float(c.get("score", 0.0)),
            doc_title=c.get("doc_title"),
            source_type=c.get("source_type", "pgvector"),
            page_image_path=(c.get("metadata") or {}).get("page_image_path"),
            doc_id=c.get("doc_id"),
        )
        for c in raw_chunks
    ]

    background_tasks.add_task(
        _log_rag_references,
        sources=sources,
        team_id=current_user.get("team", ""),
    )

    return ChatResponse(
        question=request.question,
        answer=answer,
        sources=sources,
        model=_LLM_MODEL,
        intent=intent_result.intent,
        storages=storages,
    )
