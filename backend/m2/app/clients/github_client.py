"""GitHub diff fetch client — fetches the unified diff body from the diff_url given by the PR webhook.

The GitHub PR webhook payload has no diff body, only a `diff_url` (the fetch role m1 used to have).
If `GITHUB_TOKEN` is set, an auth header is added (private repos, rate limit).
None on failure (graceful — decision skips an empty diff).
"""

from __future__ import annotations

import os

import httpx

_TIMEOUT = 30.0  # seconds


async def fetch_diff(diff_url: str) -> str | None:
    """diff_url → unified diff string. None on failure."""
    if not diff_url:
        return None
    headers = {"Accept": "application/vnd.github.v3.diff"}
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token.strip()}"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=True) as client:
            resp = await client.get(diff_url, headers=headers)
            resp.raise_for_status()
            return resp.text
    except httpx.HTTPError:
        return None
