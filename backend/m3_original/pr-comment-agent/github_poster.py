"""Posts GitHub PR comments — really posts with a token, dry run without one.

GITHUB_TOKEN environment variable set → calls the GitHub Issues Comments API with requests.
No token → saves to .dry_run_comments/PR-{n}.md.
Empty comment → returns immediately without trying to post.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import requests  # type: ignore


class GithubPosterError(Exception):
    """GitHub API error or authentication failure."""


# ── public functions ──────────────────────────────────────────────────────────

def post_comment(
    pr_url: str,
    comment_body: str,
    *,
    owner: str = "",
    repo: str = "",
    pr_num: int = 0,
) -> dict:
    """Posts a comment to a PR or saves it to a dry-run file.

    Args:
        pr_url: GitHub PR URL (e.g. "https://github.com/owner/repo/pull/42").
                Can also be specified directly with the owner/repo/pr_num keyword arguments.
        comment_body: comment body to post (markdown).

    Returns:
        {"mode": "github", "comment_id": int}
        {"mode": "dry_run", "path": str}
        {"mode": "skipped", "reason": str}

    Raises:
        GithubPosterError: when the GitHub API returns an error such as 401.
    """
    if not comment_body.strip():
        return {"mode": "skipped", "reason": "empty comment"}

    if pr_url:
        owner, repo, pr_num = _parse_pr_url(pr_url)

    token = os.getenv("GITHUB_TOKEN", "")

    if token:
        return _post_to_github(owner, repo, pr_num, comment_body, token)

    return _dry_run(pr_num, comment_body)


# ── internal functions (can be patched in tests) ──────────────────────────────

def _parse_pr_url(pr_url: str) -> tuple[str, str, int]:
    """Extracts (owner, repo, pr_num) from a GitHub PR URL."""
    pattern = r"https://github\.com/([^/]+)/([^/]+)/pull/(\d+)"
    m = re.match(pattern, pr_url)
    if not m:
        raise ValueError(f"Invalid PR URL: {pr_url!r}")
    return m.group(1), m.group(2), int(m.group(3))


def _post_to_github(
    owner: str,
    repo: str,
    pr_num: int,
    body: str,
    token: str,
) -> dict:
    """Posts a comment with the GitHub Issues Comments API."""
    url = f"https://api.github.com/repos/{owner}/{repo}/issues/{pr_num}/comments"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    response = requests.post(url, json={"body": body}, headers=headers)

    if response.status_code == 401:
        raise GithubPosterError(
            f"GitHub authentication failed (401) — check GITHUB_TOKEN."
        )
    if not response.ok:
        raise GithubPosterError(
            f"GitHub API error: {response.status_code} — {response.text}"
        )

    data = response.json()
    return {"mode": "github", "comment_id": data["id"]}


def _dry_run(pr_num: int, body: str) -> dict:
    """Without a token — saves to .dry_run_comments/PR-{n}.md."""
    out_dir = Path(".dry_run_comments")
    out_dir.mkdir(exist_ok=True)
    path = out_dir / f"PR-{pr_num}.md"
    path.write_text(body, encoding="utf-8")
    return {"mode": "dry_run", "path": str(path)}
