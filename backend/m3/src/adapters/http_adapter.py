"""m3 drop-in HTTP adapter — FastAPI, port 8004.

Endpoints:
  POST /review  — called by m1 (Orchestrator). diff fetch → pipeline → post comment → M3ReviewResponse.
  GET  /review/{owner}/{repo}/{pr_number}  — frontend lookup. Returns the saved result.

Source of truth for the m3 contract: docs/FRONTEND_INTEGRATION.md
Run: uvicorn src.adapters.http_adapter:app --port 8004
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
from typing import Any, Literal

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from contracts import Finding, ReviewInput, ReviewOutput
from src.adapters.db_adapter import insert_review_issues
from src.graph import run_review_traced

log = logging.getLogger(__name__)

app = FastAPI(title="dev3-http-adapter", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def _warmup_embedding() -> None:
    from src.embeddings import embed_texts
    try:
        await asyncio.to_thread(embed_texts, ["warmup"])
        print("http_adapter: embedding model warmed up", flush=True)
        log.info("http_adapter: embedding model warmed up")
    except Exception as exc:
        print(f"http_adapter: warmup failed (non-fatal): {exc}", flush=True)
        log.warning("http_adapter: warmup failed (non-fatal): %s", exc)


# ── in-memory result store — read by GET /review ─────────────────────────────
_result_store: dict[str, dict[str, Any]] = {}

# ── SSE stream store — read by /review/stream/{} SSE subscribers ─────────────

class _PrStream:
    """Buffers webhook pipeline events and delivers them to SSE subscribers.

    push() is called only on the asyncio event loop thread (through call_soon_threadsafe).
    subscribe() is an async generator — waits for new events and yields them in order.
    """

    def __init__(self) -> None:
        self._events: list[dict] = []
        self._done: bool = False
        self._signal: asyncio.Event = asyncio.Event()

    def push(self, event: dict) -> None:
        self._events.append(event)
        if event.get("type") in ("done", "error"):
            self._done = True
        self._signal.set()

    async def subscribe(self):
        pos = 0
        while True:
            while pos < len(self._events):
                yield self._events[pos]
                pos += 1
            if self._done:
                break
            self._signal.clear()
            # double-check: an event may have arrived in between clear()
            if pos < len(self._events):
                continue
            await self._signal.wait()


_pr_streams: dict[str, _PrStream] = {}


def _pr_key(owner: str, repo: str, pr_number: int) -> str:
    return f"{owner}/{repo}/{pr_number}"


# ── verdict mapping ───────────────────────────────────────────────────────────
_KEYWORD_MAP: dict[str, str] = {
    "CONV-API-001": "동기 HTTP 호출",
    "CONV-TIME-002": "타임존 불일치",
    "CONV-LOG-003": "비구조적 로깅",
    "CONV-DB-004": "N+1 쿼리",
    "CONV-DEP-005": "금지 의존성",
    "CONV-ERR-006": "예외 무음 처리",
    "CONV-CFG-007": "환경변수 직접 접근",
    "CONV-SQL-008": "SQL 인젝션 위험",
    "CONV-SEC-010": "클릭재킹 취약점",
    "CONV-PERF-009": "시간복잡도 위반",
    "CONV-MEM-011": "메모리 누수 (Unbounded Collection)",
}


# ── Pydantic contract models (does not use shared/contracts — separate schema) ─

# For the team /verify/tests + /analyze/performance stubs (m1 calls them before /review)
class _TeamVerifyRequest(BaseModel):
    task_id: str
    pr_id: str
    pr_diff: str = ""
    clone_url: str | None = None
    commit_sha: str | None = None
    trace_id: str | None = None
    context: Any = None
    developer: Any = None


class _TeamIssueSummary(BaseModel):
    critical: int = 0
    major: int = 0
    minor: int = 0


class _TeamVerifyResponse(BaseModel):
    task_id: str
    agent: Literal["test_verification", "performance"]
    issues: list[Any] = []
    summary: _TeamIssueSummary = _TeamIssueSummary()
    metrics: dict | None = None
    execution_ms: int = 0


class M3ReviewRequest(BaseModel):
    task_id: str
    pr_id: str
    repository: str
    pr_number: int
    static_analysis: Any = None
    security_scan: Any = None
    test_verification: Any = None
    performance: Any = None
    developer: Any = None
    trace_id: str | None = None


class M3ReviewResponse(BaseModel):
    task_id: str
    pr_id: str
    verdict: Literal["lgtm", "rework", "escalate"]
    comment_posted: bool
    comment_url: str | None
    persisted: bool
    # Extra optional fields — not in the team's source of truth. m1 pydantic ignores unknown fields, so G1 is safe.
    trace: list[dict] | None = None


# ── internal helpers ─────────────────────────────────────────────────────────

def _map_verdict(output: ReviewOutput) -> Literal["lgtm", "rework", "escalate"]:
    if output.gap_report is not None:
        return "escalate"
    violations = [f for f in (output.findings or []) if f.verdict == "violation"]
    return "rework" if violations else "lgtm"


def _verdict_reason(verdict: str, findings: list[Finding]) -> str:
    violations = [f for f in findings if f.verdict == "violation"]
    majors = sum(1 for f in violations if f.severity == "Major")
    if verdict == "rework":
        return f"Major {majors}건 → 수정 요청"
    if verdict == "escalate":
        return "지침공백 — KMS 신규 규칙 제안 첨부"
    return f"위반 0건 → 통과"


def _findings_to_issues(findings: list[Finding], chunks_source_map: dict[str, str] | None = None) -> list[dict]:
    source_map = chunks_source_map or {}
    issues = []
    for f in findings:
        if f.verdict != "violation":
            continue
        issues.append({
            "severity": f.severity,
            "file": f.file or "",
            "line": None,
            "message": f.reasoning or "",
            "rule_id": f.rule_id,
            "suggestion": f.rule_quote or "",
            "rag_context": f.rule_quote or "",
            "source_url": source_map.get(f.rule_id, ""),
        })
    return issues


def _findings_to_rich(findings: list[Finding]) -> list[dict]:
    rich = []
    for f in findings:
        if f.verdict != "violation":
            continue
        rich.append({
            "agent": "dev3",
            "severity": f.severity,
            "keyword": _KEYWORD_MAP.get(f.rule_id, f.rule_id),
            "sub_category": f.rule_id,
            "code_context": "\n".join(f.evidence_lines) if f.evidence_lines else "",
            "code_snippet": "",
            "suggestion": f.reasoning or "",
            "name_of_function": None,
            "programming_language": "python",
            "framework": None,
        })
    return rich


def _store_result(owner: str, repo: str, pr_number: int, output: ReviewOutput,
                  trace: list[dict] | None = None,
                  ragas_scores: dict | None = None) -> None:
    verdict = _map_verdict(output)
    key = f"{owner}/{repo}/{pr_number}"
    _result_store[key] = {
        "verdict": verdict,
        "verdict_reason": _verdict_reason(verdict, output.findings or []),
        "comment": output.comment_md or "",
        "issues": _findings_to_issues(output.findings or []),
        "rich_issues": _findings_to_rich(output.findings or []),
        "trace": trace or [],
        "ragas": ragas_scores or {},
    }


async def _fetch_pr_diff(owner: str, repo: str, pr_number: int) -> str:
    token = os.getenv("GITHUB_TOKEN", "")
    headers: dict[str, str] = {
        "Accept": "application/vnd.github.v3.diff",
        "User-Agent": "dev3-code-review-agent",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.get(
            f"https://api.github.com/repos/{owner}/{repo}/pulls/{pr_number}",
            headers=headers,
        )
        r.raise_for_status()
        return r.text


async def _fetch_pr_author(owner: str, repo: str, pr_number: int) -> str | None:
    """Returns the GitHub login of the PR author. None on failure."""
    token = os.getenv("GITHUB_TOKEN", "")
    headers: dict[str, str] = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "dev3-code-review-agent",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(
                f"https://api.github.com/repos/{owner}/{repo}/pulls/{pr_number}",
                headers=headers,
            )
            if r.status_code == 200:
                return r.json().get("user", {}).get("login")
    except Exception:
        pass
    return None


async def _post_github_comment(owner: str, repo: str, pr_number: int, body: str) -> tuple[bool, str | None]:
    token = os.getenv("GITHUB_TOKEN", "")
    if not token or not body:
        return False, None
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "dev3-code-review-agent",
    }
    async with httpx.AsyncClient(timeout=15) as client:
        r = await client.post(
            f"https://api.github.com/repos/{owner}/{repo}/issues/{pr_number}/comments",
            json={"body": body},
            headers=headers,
        )
    if r.status_code == 201:
        return True, r.json().get("html_url")
    log.warning("http_adapter: comment post failed status=%s", r.status_code)
    return False, None


# ── endpoints ─────────────────────────────────────────────────────────────────

@app.post("/review", response_model=M3ReviewResponse)
async def post_review(payload: M3ReviewRequest) -> M3ReviewResponse:
    owner, _, repo = payload.repository.partition("/")

    try:
        diff = await _fetch_pr_diff(owner, repo, payload.pr_number)
    except Exception as exc:
        log.warning("http_adapter: diff fetch failed: %s", exc)
        diff = ""

    inp = ReviewInput(
        diff=diff,
        file_paths=[],
        repo_meta={"pr_number": payload.pr_number, "repository": payload.repository},
    )
    # Create the SSE stream — so /review/stream subscribers can attach in real time
    key = _pr_key(owner, repo, payload.pr_number)
    stream = _PrStream()
    _pr_streams[key] = stream
    loop = asyncio.get_running_loop()

    def emit(event: dict) -> None:
        loop.call_soon_threadsafe(stream.push, event)

    github_id = await _fetch_pr_author(owner, repo, payload.pr_number)
    output, trace, ragas_scores = await asyncio.to_thread(run_review_traced, inp, emit)

    posted, comment_url = await _post_github_comment(owner, repo, payload.pr_number, output.comment_md)
    _store_result(owner, repo, payload.pr_number, output, trace, ragas_scores)
    insert_review_issues(output.findings or [], payload.pr_number, payload.repository, github_id=github_id, diff=diff)

    stored = _result_store[key]
    stream.push({
        "type": "done",
        "result": {
            "verdict": stored["verdict"],
            "verdict_reason": stored.get("verdict_reason", ""),
            "comment": stored["comment"],
            "issues": stored["issues"],
            "trace": stored.get("trace", []),
            "ragas": stored.get("ragas", {}),
        },
    })

    async def _cleanup() -> None:
        await asyncio.sleep(120)
        _pr_streams.pop(key, None)
    asyncio.create_task(_cleanup())

    log.info(
        "http_adapter: review done task_id=%s verdict=%s posted=%s",
        payload.task_id, _map_verdict(output), posted,
    )
    return M3ReviewResponse(
        task_id=payload.task_id,
        pr_id=payload.pr_id,
        verdict=_map_verdict(output),
        comment_posted=posted,
        comment_url=comment_url,
        persisted=True,
        trace=trace,
    )


@app.get("/review/{owner}/{repo}/{pr_number}")
async def get_review(owner: str, repo: str, pr_number: int) -> dict[str, Any]:
    key = f"{owner}/{repo}/{pr_number}"
    stored = _result_store.get(key)
    base = {"owner": owner, "repo": repo, "pr_number": pr_number}
    if not stored:
        return {**base, "found": False, "verdict": None, "verdict_reason": "",
                "comment": "", "issues": [], "rich_issues": []}
    return {**base, "found": True, **stored}


@app.post("/verify/tests", response_model=_TeamVerifyResponse)
async def verify_tests(payload: _TeamVerifyRequest) -> _TeamVerifyResponse:
    """Compatibility stub for the team m1 pipeline — returns an empty pass without real test analysis."""
    return _TeamVerifyResponse(task_id=payload.task_id, agent="test_verification")


@app.post("/analyze/performance", response_model=_TeamVerifyResponse)
async def analyze_performance(payload: _TeamVerifyRequest) -> _TeamVerifyResponse:
    """Compatibility stub for the team m1 pipeline — returns an empty pass without real performance analysis."""
    return _TeamVerifyResponse(task_id=payload.task_id, agent="performance")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "adapter": "dev3"}


# ── GitHub Webhook (FastAPI) ──────────────────────────────────────────────────
# With the ngrok tunnel connected to port 8004, webhook + SSE run in the same process.

async def _run_with_stream(
    owner: str, repo: str, pr_number: int, full_name: str, pr_author: str | None,
) -> None:
    """Runs the pipeline while pushing webhook events to _PrStream."""
    key = _pr_key(owner, repo, pr_number)
    stream = _PrStream()
    _pr_streams[key] = stream
    loop = asyncio.get_running_loop()

    def emit(event: dict) -> None:
        # Passes safely from inside asyncio.to_thread (sync thread) → to the event loop
        loop.call_soon_threadsafe(stream.push, event)

    try:
        diff = await _fetch_pr_diff(owner, repo, pr_number)
    except Exception as exc:
        stream.push({"type": "error", "message": f"diff fetch: {exc}"})
        return

    inp = ReviewInput(
        diff=diff,
        file_paths=[],
        repo_meta={"pr_number": pr_number, "repository": full_name},
    )
    try:
        output, trace, ragas_scores = await asyncio.to_thread(run_review_traced, inp, emit)
    except Exception as exc:
        stream.push({"type": "error", "message": f"pipeline: {exc}"})
        return

    posted, _ = await _post_github_comment(owner, repo, pr_number, output.comment_md)
    _store_result(owner, repo, pr_number, output, trace, ragas_scores)
    insert_review_issues(output.findings or [], pr_number, full_name, github_id=pr_author)

    stored = _result_store[key]
    stream.push({
        "type": "done",
        "result": {
            "verdict": stored["verdict"],
            "verdict_reason": stored.get("verdict_reason", ""),
            "comment": stored["comment"],
            "issues": stored["issues"],
            "trace": stored.get("trace", []),
            "ragas": stored.get("ragas", {}),
        },
    })
    log.info("webhook: pipeline done pr=%s/%s#%s posted=%s", owner, repo, pr_number, posted)

    async def _cleanup() -> None:
        await asyncio.sleep(120)
        _pr_streams.pop(key, None)
    asyncio.create_task(_cleanup())


@app.post("/webhook")
async def webhook_handler(request: Request) -> dict[str, Any]:
    """Receives the GitHub pull_request webhook → runs the pipeline + SSE streaming."""
    raw = await request.body()
    sig = request.headers.get("X-Hub-Signature-256", "")
    secret = os.getenv("GITHUB_WEBHOOK_SECRET", "")
    if secret:
        expected = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            return {"error": "invalid signature"}

    event_type = request.headers.get("X-GitHub-Event", "")
    data: dict = json.loads(raw) if raw else {}

    if event_type == "pull_request" and data.get("action") in ("opened",):
        full_name: str = data["repository"]["full_name"]
        pr_number: int = data["pull_request"]["number"]
        pr_author: str | None = data["pull_request"].get("user", {}).get("login")
        owner, _, repo = full_name.partition("/")
        asyncio.create_task(_run_with_stream(owner, repo, pr_number, full_name, pr_author))
        log.info("webhook: accepted PR #%s %s action=%s", pr_number, full_name, data.get("action"))
        return {"status": "accepted", "pr": pr_number}

    return {"status": "ignored", "event": event_type}


# ── SSE streaming endpoint ────────────────────────────────────────────────────

@app.get("/review/stream/{owner}/{repo}/{pr_number}")
async def stream_review_events(owner: str, repo: str, pr_number: int) -> StreamingResponse:
    """Delivers the node progress of a webhook-triggered pipeline in real time over SSE.

    Event types:
      waiting   — waiting for the pipeline to start (every second)
      node_start — node started {node, label}
      node_done  — node finished {node, label, ms, summary, ok}
      done       — pipeline finished {result: {verdict, comment, issues, trace}}
      error      — error {message}
    """
    async def generate():
        key = _pr_key(owner, repo, pr_number)

        # If a finished result is in the cache and there is no active stream, return immediately
        stored = _result_store.get(key)
        if stored and key not in _pr_streams:
            payload = {
                "type": "done",
                "result": {
                    "verdict": stored["verdict"],
                    "verdict_reason": stored.get("verdict_reason", ""),
                    "comment": stored["comment"],
                    "issues": stored["issues"],
                    "trace": stored.get("trace", []),
                },
            }
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
            return

        # If there is no active stream, wait up to 60 seconds (webhook not here yet)
        if key not in _pr_streams:
            for _ in range(60):
                yield f"data: {json.dumps({'type': 'waiting'})}\n\n"
                await asyncio.sleep(1.0)
                if key in _pr_streams:
                    break
            else:
                stored = _result_store.get(key)
                if stored:
                    yield f"data: {json.dumps({'type': 'done', 'result': stored}, ensure_ascii=False)}\n\n"
                else:
                    yield f"data: {json.dumps({'type': 'error', 'message': 'webhook signal not received within 60s'})}\n\n"
                return

        async for event in _pr_streams[key].subscribe():
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
