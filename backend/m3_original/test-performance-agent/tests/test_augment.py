"""R7 — rag/augment.py TDD tests (RAG design doc §5ⓑ, §6 middleware).

Search results (docs) → rag_context string format for comments. Qualitative guides only.
augment_issues: searches with each issue's message → fills issue.rag_context (retriever can be injected).
No DB or LLM needed — isolated tests with pure formatting + an injected fake search.
"""
from contracts import Issue


# ─── formatter ────────────────────────────────────────────────────────────────
def test_format_context_includes_title_url_content():
    from rag.augment import format_context
    docs = [{"doc_title": "ORM 가이드", "source_url": "http://wiki/orm",
             "content": "우리 팀은 selectinload 표준"}]
    out = format_context(docs)
    assert "ORM 가이드" in out
    assert "http://wiki/orm" in out
    assert "selectinload" in out


def test_format_context_empty_docs_returns_empty():
    from rag.augment import format_context
    assert format_context([]) == ""


def test_format_context_no_url_no_markdown_link():
    from rag.augment import format_context
    out = format_context([{"doc_title": "가이드", "content": "내용"}])
    assert "가이드" in out
    assert "](" not in out  # Without a url, the markdown link format is not used


# ─── middleware (injected retriever) ──────────────────────────────────────────
def test_augment_issues_fills_rag_context():
    from rag.augment import augment_issues
    issue = Issue(severity="Major", file="src/x.py", line=7,
                  message="N+1 쿼리 발생", rule_id="PERF-002")

    def fake_search(query):
        assert query == "N+1 쿼리 발생"   # Risk 4: the whole message
        return [{"doc_title": "ORM 가이드", "source_url": "http://wiki/orm",
                 "content": "selectinload 표준"}]

    augment_issues([issue], search=fake_search)
    assert "selectinload" in issue.rag_context
    assert "http://wiki/orm" in issue.rag_context


def test_augment_issues_no_docs_leaves_empty_context():
    from rag.augment import augment_issues
    issue = Issue(severity="Minor", file="src/x.py", line=1,
                  message="무관한 이슈", rule_id="TEST-004")
    augment_issues([issue], search=lambda q: [])
    assert issue.rag_context == ""
