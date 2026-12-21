import pytest
from langsmith.run_helpers import tracing_context


@pytest.fixture(autouse=True)
def _reset_skip_ragas_eval(monkeypatch):
    """Prevents SKIP_RAGAS_EVAL=true in .env from leaking in as a container environment variable and
    always skipping the RAGAS evaluation loop. Tests that call monkeypatch.setenv explicitly are unaffected."""
    monkeypatch.delenv("SKIP_RAGAS_EVAL", raising=False)


@pytest.fixture(autouse=True)
def _disable_langsmith_tracing():
    """Disables tracing by default so that the @traceable decorators added in T11–T14 (curator_agent/rag_search/
    build_card/ragas_eval/embed_query_fields/generate_card) do not send network requests to the real
    LangSmith during tests. Individual tests can override this inside the block with their own
    tracing_context(enabled=True, ...)."""
    with tracing_context(enabled=False):
        yield
