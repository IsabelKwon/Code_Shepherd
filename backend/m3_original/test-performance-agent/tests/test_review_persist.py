"""persist.save_review / get_review — TDD for saving/fetching m3 /review results.

Isolates the local SQLite (DB_PATH) in a temporary file.
- after saving, restores {verdict, comment, issues} by the key (owner, repo, pr_number).
- saving the same key again → UPSERT (overwrite).
- fetching a missing key → None (empty result).
"""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import persist as p  # noqa: E402


class TestReviewPersist:
    def setup_method(self):
        self._tf = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self._db_path = self._tf.name
        self._tf.close()
        self._orig = p.DB_PATH
        p.DB_PATH = self._db_path

    def teardown_method(self):
        p.DB_PATH = self._orig
        try:
            os.remove(self._db_path)
        except OSError:
            pass

    def test_save_then_get_roundtrip(self):
        issues = [{"severity": "Critical", "rule_id": "SEC-001", "file": "a.py", "line": 3}]
        p.save_review("octocat", "hello", 5, "escalate", "## 코멘트", issues)

        got = p.get_review("octocat", "hello", 5)
        assert got is not None
        assert got["verdict"] == "escalate"
        assert got["comment"] == "## 코멘트"
        assert got["issues"] == issues

    def test_save_is_upsert(self):
        p.save_review("octocat", "hello", 5, "rework", "v1", [])
        p.save_review("octocat", "hello", 5, "lgtm", "v2", [{"rule_id": "X"}])

        got = p.get_review("octocat", "hello", 5)
        assert got["verdict"] == "lgtm"      # Overwritten with the latest value
        assert got["comment"] == "v2"
        assert got["issues"] == [{"rule_id": "X"}]

    def test_get_missing_returns_none(self):
        assert p.get_review("nobody", "nope", 999) is None
