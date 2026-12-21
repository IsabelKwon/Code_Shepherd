"""M4 curriculum and verdict stub."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import router as learning_router
from shared.contracts import (
    M4CurriculumRequest,
    M4CurriculumResponse,
    M4EvaluateRequest,
    M4EvaluateResponse,
)
from shared.logging import TraceIDMiddleware, configure_logging


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    yield


app = FastAPI(title="code-shepherd m4-curriculum-stub", version="0.1.0", lifespan=lifespan)
# The frontend (Vite, localhost:5173) calls m4 (localhost:8005) directly on a separate port (FRONTEND_SPEC Section 0
# m4Api) — a cross-origin call that does not go through the api-core proxy, so preflight is blocked without the CORS middleware.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(TraceIDMiddleware)
app.include_router(learning_router)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "m4-curriculum"}


@app.post("/evaluate", response_model=M4EvaluateResponse)
async def evaluate(payload: M4EvaluateRequest) -> M4EvaluateResponse:
    """Evaluation and verdict stub."""
    return M4EvaluateResponse(
        task_id=payload.task_id,
        pr_id=payload.pr_id,
        verdict="lgtm",
        comment_body="Stub — evaluation pipeline not implemented yet",
        execution_ms=0,
    )


@app.post("/curriculum", response_model=M4CurriculumResponse)
async def curriculum(payload: M4CurriculumRequest) -> M4CurriculumResponse:
    """Curriculum generation stub."""
    return M4CurriculumResponse(
        task_id=payload.task_id,
        developer_id=payload.developer.id,
        roadmap=[],
        message="Stub — curriculum generation not implemented yet",
    )
