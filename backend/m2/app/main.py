"""M2 static analysis and security scan stub.

The endpoints return the MODULE_CONTRACT §Module 2 contract (AgentResult).
AgentResult is a superset of M2AnalyzeResponse, so it is backward compatible with the m1/m3 call paths.
(see backend/m2/MODULE_CONTRACT.md)
"""

import asyncio
import os
import pathlib
import re
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI

from fastapi.responses import JSONResponse

from app import progress
from app.contract import (
    AgentResult,
    M2OrchestrateRequest,
    M2OrchestrateResponse,
)
from app.db import fetch_scan_results_by_task
from app.orchestrator import run_m2_orchestration, run_single_agent
from app.webhook import router as webhook_router
from shared.contracts import M2AnalyzeRequest
from shared.logging import TraceIDMiddleware, configure_logging

# Root of the eval case dataset (container mount path). Reads and analyzes vulnerable.py per case.
M2_CASE_ROOT = os.getenv(
    "M2_CASE_ROOT",
    "/app/service/pj3_data/datasets/JH_PJ3/m2dataset/m2_mixed_case",
)
# case_name allowlist — blocks directory traversal (only letters/digits/_/-)
_CASE_NAME_RE = re.compile(r"^[\w-]+$")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    yield


app = FastAPI(title="code-shepherd m2-analysis-stub", version="0.1.0", lifespan=lifespan)
app.add_middleware(TraceIDMiddleware)
app.include_router(webhook_router)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "m2-analysis"}


@app.post("/analyze/static", response_model=AgentResult)
async def analyze_static(payload: M2AnalyzeRequest) -> AgentResult:
    """Pylint / Radon / ESLint static analysis."""
    return await run_single_agent(payload, "static_analysis")


@app.post("/analyze/security", response_model=AgentResult)
async def analyze_security(payload: M2AnalyzeRequest) -> AgentResult:
    """Bandit / Semgrep security scan (OWASP Top 10)."""
    return await run_single_agent(payload, "security_scan")


@app.post("/orchestrate/review", response_model=M2OrchestrateResponse)
async def orchestrate_review(payload: M2OrchestrateRequest) -> M2OrchestrateResponse:
    """m2 mini-orchestrator — coordinates static + security analysis of one PR through to the m4 verdict."""
    return await run_m2_orchestration(payload)


def _to_unified_diff(abs_path: str, content: str) -> str:
    """Converts a whole file to a unified diff of new additions (ported from run_case.py:_to_unified_diff)."""
    lines = content.splitlines()
    header = f"--- /dev/null\n+++ b/{abs_path}\n@@ -0,0 +1,{len(lines)} @@\n"
    body = "\n".join(f"+{line}" for line in lines)
    return header + body


@app.post("/orchestrate/run-case/{case_name}")
async def run_case(case_name: str) -> JSONResponse:
    """Actually runs the analysis of an eval case and returns task_id immediately (runs in the background).

    The frontend polls GET /orchestrate/status/{task_id} with the returned task_id
    to visualize the pipeline stages in real time.
    """
    if not _CASE_NAME_RE.match(case_name):
        return JSONResponse({"error": "invalid case_name"}, status_code=400)

    py_file = pathlib.Path(M2_CASE_ROOT) / case_name / "vulnerable.py"
    if not py_file.is_file():
        return JSONResponse({"error": f"case not found: {case_name}"}, status_code=404)

    code = py_file.read_text(encoding="utf-8")
    # Use a relative path in the header — analyzer._materialize restores files into a temporary directory,
    # so the real dataset files are not touched (an absolute path would ignore the temp root and overwrite the original,
    # making uvicorn --reload restart mid-analysis and kill the background analysis).
    rel_path = f"{case_name}/vulnerable.py"
    diff = _to_unified_diff(rel_path, code)

    # Trailing number of case_name → pr_number (100+N). Matches github_pr_number (101~) of MIXED_CASES in the frontend.
    m = re.search(r"(\d+)$", case_name)
    pr_number = 100 + int(m.group(1)) if m else None
    pr_id = str(pr_number) if pr_number is not None else case_name

    task_id = str(uuid.uuid4())
    req = M2OrchestrateRequest(
        task_id=task_id,
        pr_id=pr_id,
        pr_diff=diff,
        pr_number=pr_number,
        developer={"id": "00000000-0000-0000-0000-000000000001", "skill_level": "junior", "tech_stack": ["python"]},
    )

    progress.start(task_id)
    asyncio.create_task(run_m2_orchestration(req, task_id))
    return JSONResponse({"task_id": task_id, "pr_id": pr_id})


@app.get("/orchestrate/status/{task_id}")
async def orchestrate_status(task_id: str) -> JSONResponse:
    """Returns the progress (status/ms per stage and the result) of an analysis started with run-case."""
    st = progress.get(task_id)
    if st is None:
        return JSONResponse({"error": "task not found"}, status_code=404)
    return JSONResponse(st)


def _display_file(path: str | None) -> str | None:
    """File path for UI display — shortens run-case absolute paths to paths relative to the case."""
    if not path:
        return None
    marker = "m2_mixed_case/"
    idx = path.find(marker)
    return path[idx + len(marker):] if idx >= 0 else path


async def _build_review_response(rows: list) -> dict:
    issues = [
        {
            "severity": r["severity"],
            "file": _display_file(r["file"]),
            "line": r["line"],
            "message": r["message"],
            "rule_id": r["rule_id"],
            "suggestion": r["suggestion"],
        }
        for r in rows
    ]
    found = len(issues) > 0
    critical = sum(1 for i in issues if i["severity"] == "Critical")
    verdict = "rework" if critical > 0 else ("lgtm" if found else None)
    return {
        "found": found,
        "verdict": verdict,
        "comment": f"m2 분석 결과: Critical {critical}건 포함 총 {len(issues)}건",
        "issues": issues,
    }


@app.get("/scan-results/{pr_id}")
async def get_scan_results(pr_id: str) -> JSONResponse:
    """Returns the scan results stored under pr_id in the SecurityPage format."""
    from app.db import AsyncSessionLocal
    from sqlalchemy import text

    async with AsyncSessionLocal() as s:
        rows = (await s.execute(text("""
            SELECT si.severity, si.rule_id, si.file, si.line, si.message, si.suggestion
            FROM scan_executions se
            JOIN scan_issues si ON si.scan_id = se.id
            WHERE se.pr_id = :pr_id
            ORDER BY se.id DESC
        """), {"pr_id": pr_id})).mappings().all()

    return JSONResponse(await _build_review_response(rows))


@app.get("/scan-results/task/{task_id}")
async def get_scan_results_by_task(task_id: str) -> JSONResponse:
    """Returns the scan results stored under task_id in the SecurityPage format."""
    from app.db import AsyncSessionLocal
    from sqlalchemy import text

    async with AsyncSessionLocal() as s:
        rows = (await s.execute(text("""
            SELECT si.severity, si.rule_id, si.file, si.line, si.message, si.suggestion
            FROM scan_executions se
            JOIN scan_issues si ON si.scan_id = se.id
            WHERE se.task_id = :task_id
            ORDER BY se.id
        """), {"task_id": task_id})).mappings().all()

    return JSONResponse(await _build_review_response(rows))
