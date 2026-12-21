"""Task 11: prepare/repo.py — shallow clone + checkout(commit_sha) TDD."""
import subprocess
from unittest.mock import patch, MagicMock, call
import pytest

from prepare.repo import prepare_repo
from contracts import RepoInfo


# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────

def _make_repo(clone_url="https://github.com/test/repo.git", commit_sha="abc123def456"):
    return RepoInfo(clone_url=clone_url, commit_sha=commit_sha)


def _ok():
    """Successful subprocess.run return value."""
    m = MagicMock()
    m.returncode = 0
    m.stdout = b""
    m.stderr = b""
    return m


# ──────────────────────────────────────────────
# Test 1: checks the order shallow clone → fetch → checkout
# ──────────────────────────────────────────────

def test_prepare_repo_calls_clone_fetch_checkout(tmp_path):
    """prepare_repo calls subprocess in the order clone → fetch → checkout."""
    repo = _make_repo()
    with patch("prepare.repo.subprocess.run", return_value=_ok()) as mock_run, \
         patch("prepare.repo.tempfile.mkdtemp", return_value=str(tmp_path)):
        result = prepare_repo(repo)

    calls = mock_run.call_args_list
    assert len(calls) == 3

    # 1) clone --depth 1
    clone_cmd = calls[0][0][0]
    assert clone_cmd[0] == "git"
    assert "clone" in clone_cmd
    assert "--depth" in clone_cmd
    assert "1" in clone_cmd
    assert repo.clone_url in clone_cmd

    # 2) fetch --depth 1 origin <sha>
    fetch_cmd = calls[1][0][0]
    assert "fetch" in fetch_cmd
    assert repo.commit_sha in fetch_cmd

    # 3) checkout <sha>
    checkout_cmd = calls[2][0][0]
    assert "checkout" in checkout_cmd
    assert repo.commit_sha in checkout_cmd


# ──────────────────────────────────────────────
# Test 2: the return value must be a string path
# ──────────────────────────────────────────────

def test_prepare_repo_returns_string_path(tmp_path):
    """prepare_repo returns the working folder path (str)."""
    repo = _make_repo()
    with patch("prepare.repo.subprocess.run", return_value=_ok()), \
         patch("prepare.repo.tempfile.mkdtemp", return_value=str(tmp_path)):
        result = prepare_repo(repo)

    assert isinstance(result, str)
    assert len(result) > 0


# ──────────────────────────────────────────────
# Test 3: creates the working directory with tempfile.mkdtemp (avoids the read-only .git problem on Windows)
# ──────────────────────────────────────────────

def test_prepare_repo_uses_tempfile_mkdtemp(tmp_path):
    """Uses tempfile.mkdtemp to avoid the read-only .git problem on Windows."""
    repo = _make_repo()
    with patch("prepare.repo.subprocess.run", return_value=_ok()) as mock_run, \
         patch("prepare.repo.tempfile.mkdtemp", return_value=str(tmp_path)) as mock_mkdtemp:
        prepare_repo(repo)

    mock_mkdtemp.assert_called_once()


# ──────────────────────────────────────────────
# Test 4: RuntimeError when the clone fails
# ──────────────────────────────────────────────

def test_prepare_repo_raises_on_clone_failure(tmp_path):
    """git clone failure (returncode != 0) → RuntimeError."""
    repo = _make_repo()
    fail = MagicMock()
    fail.returncode = 128
    fail.stderr = b"fatal: repository not found"

    with patch("prepare.repo.subprocess.run", return_value=fail), \
         patch("prepare.repo.tempfile.mkdtemp", return_value=str(tmp_path)):
        with pytest.raises(RuntimeError, match="clone"):
            prepare_repo(repo)


# ──────────────────────────────────────────────
# Test 5: git -C <work_dir> fetch/checkout form (run separately)
# ──────────────────────────────────────────────

def test_prepare_repo_uses_git_dash_C(tmp_path):
    """Runs the subcommands in the form `git -C <work_dir> fetch/checkout`."""
    repo = _make_repo()
    with patch("prepare.repo.subprocess.run", return_value=_ok()) as mock_run, \
         patch("prepare.repo.tempfile.mkdtemp", return_value=str(tmp_path)):
        prepare_repo(repo)

    calls = mock_run.call_args_list
    fetch_cmd = calls[1][0][0]
    checkout_cmd = calls[2][0][0]

    # fetch/checkout must use the git -C <dir> form
    assert fetch_cmd[1] == "-C"
    assert checkout_cmd[1] == "-C"


# ──────────────────────────────────────────────
# Test 6: fetch/checkout skipped without commit_sha
# ──────────────────────────────────────────────

def test_prepare_repo_skips_fetch_when_no_sha(tmp_path):
    """If commit_sha is an empty string, skips fetch/checkout and returns only the path."""
    repo = RepoInfo(clone_url="https://github.com/test/repo.git", commit_sha="")
    with patch("prepare.repo.subprocess.run", return_value=_ok()) as mock_run, \
         patch("prepare.repo.tempfile.mkdtemp", return_value=str(tmp_path)):
        result = prepare_repo(repo)

    # Only 1 clone call (fetch and checkout skipped)
    assert mock_run.call_count == 1
    assert isinstance(result, str)
