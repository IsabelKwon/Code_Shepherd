"""RAG connection in main.run — calls rag.augment only when RAG_ENABLED (disabled by default).

Off by default: so BGE-M3 loading and GCP access do not happen normally or in tests (isolation).
on (RAG_ENABLED=1): searches the in-house conventions for detected issues and fills rag_context.
"""
from unittest.mock import patch

import main
from contracts import Developer, Dev3Input, Issue, RepoInfo


def _inp() -> Dev3Input:
    return Dev3Input(
        task_id="t", scan_id=1, pr_id="P",
        pr_diff=("diff --git a/src/posts.py b/src/posts.py\n"
                 "+++ b/src/posts.py\n@@ -0,0 +1 @@\n+x=1\n"),
        repo=RepoInfo(clone_url="", commit_sha=""), developer=Developer(id="d"),
    )


def _detector_patches():
    n1 = Issue(severity="Major", file="src/posts.py", line=1,
               message="N+1", rule_id="PERF-002")
    return [
        patch("main.coverage.measure", return_value=([], None)),
        patch("main.missing_funcs.detect", return_value=[]),
        patch("main.nplus1.detect", return_value=[n1]),
        patch("main.complexity.detect", return_value=[]),
    ]


def _run(tmp_path):
    ps = _detector_patches()
    for p in ps:
        p.start()
    try:
        return main.run(_inp(), str(tmp_path))
    finally:
        for p in ps:
            p.stop()


def test_rag_augment_called_when_enabled(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_ENABLED", "1")
    calls = {"n": 0}
    monkeypatch.setattr(main.rag_augment, "augment_issues",
                        lambda issues: calls.__setitem__("n", calls["n"] + 1))
    _run(tmp_path)
    assert calls["n"] >= 1


def test_rag_augment_skipped_when_disabled(tmp_path, monkeypatch):
    monkeypatch.delenv("RAG_ENABLED", raising=False)
    calls = {"n": 0}
    monkeypatch.setattr(main.rag_augment, "augment_issues",
                        lambda issues: calls.__setitem__("n", 1))
    _run(tmp_path)
    assert calls["n"] == 0
