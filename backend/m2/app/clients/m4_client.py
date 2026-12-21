"""Client that calls m4 `/evaluate` — graceful fallback.

Returns None if `M4_URL` is missing or the call fails (the analysis itself is not stopped).
Uses only the shared contract (M4EvaluateRequest/Response), so the m4 code is not modified.
"""

from __future__ import annotations

import os

import httpx

from shared.contracts import M4EvaluateRequest, M4EvaluateResponse

_TIMEOUT = 30.0  # seconds


def _base_url() -> str | None:
    url = os.getenv("M4_URL") or os.getenv("M4_BASE_URL")
    return url.rstrip("/") if url else None


async def evaluate(req: M4EvaluateRequest) -> M4EvaluateResponse | None:
    """Calls m4 `/evaluate`. None if not configured or on failure (graceful)."""
    base = _base_url()
    if not base:
        return None
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.post(
                f"{base}/evaluate", json=req.model_dump(mode="json")
            )
            resp.raise_for_status()
            return M4EvaluateResponse(**resp.json())
    except (httpx.HTTPError, ValueError):
        return None
