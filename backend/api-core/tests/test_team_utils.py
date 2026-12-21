"""TDD: normalize_github_repo — input format normalization & validation."""

import pytest

from app.services.team_utils import normalize_github_repo


# ---------------------------------------------------------------------------
# Normal cases
# ---------------------------------------------------------------------------

def test_owner_repo_format_passes():
    assert normalize_github_repo("owner/repo") == "owner/repo"


def test_full_https_url_extracted():
    """Bug fixed today — extract owner/repo when a full URL is entered."""
    assert normalize_github_repo("https://github.com/akdlemfla24-dotcom/first_work") == "akdlemfla24-dotcom/first_work"


def test_full_url_with_git_suffix():
    assert normalize_github_repo("https://github.com/owner/repo.git") == "owner/repo"


def test_full_url_with_trailing_slash():
    assert normalize_github_repo("https://github.com/owner/repo/") == "owner/repo"


def test_http_url_also_accepted():
    assert normalize_github_repo("http://github.com/owner/repo") == "owner/repo"


def test_leading_trailing_whitespace_stripped():
    assert normalize_github_repo("  owner/repo  ") == "owner/repo"


def test_hyphen_dot_underscore_in_names():
    assert normalize_github_repo("my-org/my_repo.v2") == "my-org/my_repo.v2"


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------

def test_empty_string_raises():
    with pytest.raises(ValueError):
        normalize_github_repo("")


def test_no_slash_raises():
    with pytest.raises(ValueError):
        normalize_github_repo("just-a-name")


def test_only_slash_raises():
    with pytest.raises(ValueError):
        normalize_github_repo("/")


def test_three_segments_raises():
    """Reject the owner/repo/extra format."""
    with pytest.raises(ValueError):
        normalize_github_repo("owner/repo/extra")


def test_special_chars_raises():
    with pytest.raises(ValueError):
        normalize_github_repo("owner/repo name")


def test_non_github_url_raises():
    """Reject other domains such as gitlab.com."""
    with pytest.raises(ValueError):
        normalize_github_repo("https://gitlab.com/owner/repo")
