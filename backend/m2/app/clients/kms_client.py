"""Client that calls m0 KMS `/kms/search` — graceful fallback.

Actual m0 contract (backend/m0/app/routes/kms_routes.py):
  GET /kms/search?q=<query>&limit=<n>&category=<opt>
  → SearchResponse { query, results: [{chunk_id, content, score, ...}], total }

Returns None if `M0_URL` is missing or the call fails (a KMS search failure does not
stop the m2 analysis — it continues with an empty context).
The request/response contract (app.contract.KmsSearch*) is kept inside m2, and only a
subset of the m0 response (chunk_id/content/score) is used — m0 is not modified.
"""

from __future__ import annotations

import os
import time

import httpx

from app.contract import KmsSearchRequest, KmsSearchResponse

_TIMEOUT = 10.0  # seconds


def _base_url() -> str | None:
    url = os.getenv("M0_URL") or os.getenv("M0_BASE_URL")
    return url.rstrip("/") if url else None


def _service_token() -> str | None:
    """Issues a JWT for service-to-service calls with JWT_SECRET. None if the dependency is missing."""
    secret = os.getenv("JWT_SECRET")
    if not secret:
        return None
    try:
        import jwt  # PyJWT — included in the shared package
        payload = {
            "sub": "m2-service",
            "role": "admin",
            "user_id": "00000000-0000-0000-0000-000000000001",
            "department_id": "00000000-0000-0000-0000-000000000001",
            "iat": int(time.time()),
            "exp": int(time.time()) + 3600,
        }
        return jwt.encode(payload, secret, algorithm="HS256")
    except Exception:
        return None


async def search(req: KmsSearchRequest) -> KmsSearchResponse | None:
    """Calls m0 `GET /kms/search`. None if not configured, on failure or on 404 (graceful).

    Maps KmsSearchRequest.query/top_k → m0 query parameters q/limit.
    Takes only results from the response and parses them into KmsSearchResponse (extra fields are ignored).
    """
    base = _base_url()
    if not base:
        return None
    params = {"q": req.query, "limit": req.top_k}
    headers = {}
    token = _service_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(f"{base}/kms/search", params=params, headers=headers)
            resp.raise_for_status()
            return KmsSearchResponse(**resp.json())
    except (httpx.HTTPError, ValueError):
        return None
