"""prepare/repo.py — shallow clone + git checkout(commit_sha).

Avoids the read-only .git problem on Windows: creates an isolated working folder with tempfile.mkdtemp.
Flow:
  1. git clone --depth 1 <url> <work_dir>
  2. If there is a commit_sha: git -C <work_dir> fetch --depth 1 origin <sha>
  3.                      git -C <work_dir> checkout <sha>
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from contracts import RepoInfo


def prepare_repo(repo: RepoInfo) -> str:
    """Shallow-clones the repo, checks out commit_sha and returns the working folder path."""
    work_dir = tempfile.mkdtemp(prefix="dev3_repo_")

    _run_git(["git", "clone", "--depth", "1", repo.clone_url, work_dir], step="clone")

    if repo.commit_sha:
        _run_git(
            ["git", "-C", work_dir, "fetch", "--depth", "1", "origin", repo.commit_sha],
            step="fetch",
        )
        _run_git(
            ["git", "-C", work_dir, "checkout", repo.commit_sha],
            step="checkout",
        )

    return work_dir


def _run_git(cmd: list[str], step: str) -> None:
    result = subprocess.run(cmd, capture_output=True)
    if result.returncode != 0:
        raise RuntimeError(
            f"git {step} failed (exit {result.returncode}): "
            f"{result.stderr.decode(errors='replace').strip()}"
        )
