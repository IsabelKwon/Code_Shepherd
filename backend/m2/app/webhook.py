"""GitHub PR webhook entry point — independent m2 trigger.

After the design change ("end-to-end per module"), m2 receives PR webhooks directly without going through m1.
Flow: verify signature → filter action → parse payload → fetch diff → run_m2_orchestration.

Processing model: **synchronous** (Phase 1 analysis is light — mostly static/security tools). Returns the result directly.
If it becomes heavy, it can switch to 202 accepted + background (later).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets

from fastapi import APIRouter, Header, HTTPException, Request

from app.clients.github_client import fetch_diff
from app.contract import M2OrchestrateRequest, M2OrchestrateResponse
from app.orchestrator import run_m2_orchestration
from shared.contracts import DeveloperProfile

router = APIRouter()

# PR actions to process — others (closed/labeled etc.) are ignored.
_HANDLED_ACTIONS = {"opened", "reopened", "synchronize", "ready_for_review"}


def verify_signature(secret: str | None, body: bytes, signature: str | None) -> bool:
    """Verifies the GitHub HMAC-SHA256 signature.

    - secret not set (development mode): verification skipped (True).
    - secret set: True only if the signature header matches.
    """
    if not secret:
        return True
    if not signature or not signature.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def _build_request(payload: dict) -> M2OrchestrateRequest | None:
    """GitHub pull_request webhook payload → M2OrchestrateRequest.

    The payload has no diff body, so it is not filled here; the caller fetches diff_url and injects it.
    None if the required field (pull_request) is missing.
    """
    pr = payload.get("pull_request")
    if not isinstance(pr, dict):
        return None
    repo = payload.get("repository") or {}
    author = pr.get("user") or {}
    number = pr.get("number")
    return M2OrchestrateRequest(
        task_id=secrets.token_hex(16),
        pr_id=str(pr.get("id") or number or "unknown"),
        pr_diff="",  # Filled by the caller with the fetch_diff result
        repository=repo.get("full_name"),
        pr_number=number,
        developer=(
            DeveloperProfile(id=author["login"]) if author.get("login") else None
        ),
        trace_id=f"pr_{secrets.token_hex(6)}",
    )


@router.post("/webhook/github", response_model=M2OrchestrateResponse)
async def github_webhook(
    request: Request,
    x_github_event: str | None = Header(default=None),
    x_hub_signature_256: str | None = Header(default=None),
) -> M2OrchestrateResponse:
    """Receives a GitHub PR webhook → orchestrates static + security analysis."""
    body = await request.body()

    secret = os.getenv("GITHUB_WEBHOOK_SECRET")
    if not verify_signature(secret, body, x_hub_signature_256):
        raise HTTPException(status_code=401, detail="invalid webhook signature")

    if x_github_event != "pull_request":
        # Other events such as ping are received and ignored.
        return M2OrchestrateResponse(
            task_id="-",
            pr_id="-",
            status="skip",
            skip_reason=f"unhandled event: {x_github_event}",
        )

    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="invalid JSON body") from None

    action = payload.get("action")
    if action not in _HANDLED_ACTIONS:
        return M2OrchestrateResponse(
            task_id="-",
            pr_id="-",
            status="skip",
            skip_reason=f"unhandled action: {action}",
        )

    req = _build_request(payload)
    if req is None:
        raise HTTPException(status_code=400, detail="missing pull_request in payload")

    pr = payload["pull_request"]
    diff = await fetch_diff(pr.get("diff_url", ""))
    if diff is None:
        # If the diff cannot be fetched there is nothing to analyze → skip (does not stop the pipeline).
        return M2OrchestrateResponse(
            task_id=req.task_id,
            pr_id=req.pr_id,
            status="skip",
            skip_reason="diff fetch 실패",
            trace_id=req.trace_id,
        )

    req.pr_diff = diff
    return await run_m2_orchestration(req)
