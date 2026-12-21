"""M5 GraphDB + YouTube recommendation service."""

import os
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, HTTPException, Query

from shared.contracts import M5ExtractRequest, M5ExtractResponse
from shared.logging import TraceIDMiddleware, configure_logging
from app.neo4j_client import close_driver
from app.graph_query import (
    fetch_concept,
    fetch_mechanism,
    fetch_overview,
    ConceptGraphResponse,
    MechanismGraphResponse,
    GraphOverviewResponse,
)
from app.schemas import RankedRecommendRequest, RankedRecommendResponse, VideoResult
from app.keyword_builder import build_queries
from app.youtube_client import search_one

log = structlog.get_logger()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    yield
    await close_driver()


app = FastAPI(title="code-shepherd m5-graph-youtube", version="0.2.0", lifespan=lifespan)
app.add_middleware(TraceIDMiddleware)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "m5-graph-youtube"}


@app.post("/extract", response_model=M5ExtractResponse)
async def extract(payload: M5ExtractRequest) -> M5ExtractResponse:
    return M5ExtractResponse(
        task_id=payload.task_id,
        doc_id=payload.doc_id,
        status="accepted",
        message="Stub — entity extraction not implemented yet",
    )


# ── graph API ─────────────────────────────────────────────────────────────────

@app.get("/graph/overview", response_model=GraphOverviewResponse)
async def get_graph_overview() -> GraphOverviewResponse:
    """Returns all Concept and Mechanism nodes — for the frontend's initial graph render."""
    return await fetch_overview()


@app.get("/graph/concept", response_model=ConceptGraphResponse)
async def get_concept(
    keyword: str = Query(..., description="조회할 Concept 이름 (대소문자 무관)"),
) -> ConceptGraphResponse:
    result = await fetch_concept(keyword)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Concept '{keyword}' not found")
    return result


@app.get("/graph/mechanism/{mechanism_name}", response_model=MechanismGraphResponse)
async def get_mechanism(mechanism_name: str) -> MechanismGraphResponse:
    result = await fetch_mechanism(mechanism_name)
    if result is None:
        raise HTTPException(
            status_code=404, detail=f"Mechanism '{mechanism_name}' not found"
        )
    return result


# ── YouTube ranking recommendation API ────────────────────────────────────────

@app.post("/youtube/ranked", response_model=RankedRecommendResponse)
async def youtube_ranked(payload: RankedRecommendRequest) -> RankedRecommendResponse:
    """Recommends 5 ranked YouTube videos based on the selected concept, mechanism and code."""
    if not os.getenv("YOUTUBE_API_KEY"):
        raise HTTPException(
            status_code=503,
            detail="YOUTUBE_API_KEY is not set. Please add the key to .env.",
        )

    concept = await fetch_concept(payload.concept_name)
    if concept is None:
        raise HTTPException(
            status_code=404, detail=f"Concept '{payload.concept_name}' not found"
        )

    queries, labels = build_queries(
        concept_name=concept.concept_name,
        mechanism_name=payload.mechanism_name,
        code_lang=payload.code_lang,
        code_framework=payload.code_framework,
        cwe_id=concept.cwe_id,
        owasp_id=concept.owasp_id,
        affected_components=concept.affected_components,
    )

    # One YouTube API call per query — processed one by one to stay safely within the API quota
    videos: list[VideoResult] = []
    for idx, query in enumerate(queries):
        rank = idx + 1
        try:
            result = await search_one(query)
        except Exception as exc:
            # The URL contains the API key, so the full exc message is not written to the log
            safe_error = type(exc).__name__
            if hasattr(exc, "response") and exc.response is not None:  # type: ignore[union-attr]
                safe_error += f" {exc.response.status_code}"  # type: ignore[union-attr]
            log.warning("youtube_search_failed", rank=rank, query=query, error=safe_error)
            result = None

        if result:
            videos.append(
                VideoResult(
                    rank=rank,
                    recommendation_type=labels.get(rank, "관련 영상"),
                    query_used=query,
                    title=result["title"],
                    url=result["url"],
                    thumbnail=result.get("thumbnail"),
                    channel_title=result.get("channel_title"),
                )
            )

    return RankedRecommendResponse(concept_name=concept.concept_name, videos=videos)
