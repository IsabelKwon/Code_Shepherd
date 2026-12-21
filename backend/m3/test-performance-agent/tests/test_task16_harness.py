"""Task 16 — harness.py TDD tests.

Key checks:
  1. Without a key: no-op → returns the original function, all existing tests pass
  2. With a key (MOCK): langsmith.traceable is called exactly once
  3. Importing must not fail even where langsmith is not installed (lazy import)
"""
import importlib
import os
import sys
from unittest.mock import MagicMock, patch


# ════════════════════════════════════════════
# 1. No key — no-op check (★ the normal state in this session)
# ════════════════════════════════════════════

def test_instrument_no_key_returns_original_fn(monkeypatch):
    """Without LANGCHAIN_API_KEY, the decorator returns the original function unchanged."""
    monkeypatch.delenv("LANGCHAIN_API_KEY", raising=False)

    # Fresh import of harness (isolates state from other tests)
    import harness
    importlib.reload(harness)

    def my_fn(x):
        return x * 2

    wrapped = harness.instrument("test_tool")(my_fn)
    assert wrapped is my_fn, "without a key, instrument() must return the original function unchanged"


def test_instrument_no_key_fn_executes_correctly(monkeypatch):
    """A decorated function works normally without a key."""
    monkeypatch.delenv("LANGCHAIN_API_KEY", raising=False)

    import harness
    importlib.reload(harness)

    @harness.instrument("test_tool")
    def add(a, b):
        return a + b

    assert add(3, 4) == 7


def test_instrument_no_key_run_type_llm_noop(monkeypatch):
    """No-op without a key even with run_type='llm'."""
    monkeypatch.delenv("LANGCHAIN_API_KEY", raising=False)

    import harness
    importlib.reload(harness)

    def llm_call(prompt):
        return f"answer:{prompt}"

    wrapped = harness.instrument("llm_call", "llm")(llm_call)
    assert wrapped is llm_call
    assert wrapped("hi") == "answer:hi"


def test_instrument_no_import_error_without_langsmith(monkeypatch):
    """Importing harness does not fail without the langsmith package (lazy import)."""
    monkeypatch.delenv("LANGCHAIN_API_KEY", raising=False)

    # Remove langsmith from sys.modules to simulate it not being installed
    original = sys.modules.pop("langsmith", None)
    try:
        import harness
        importlib.reload(harness)
        # The decorator must also work without exceptions
        @harness.instrument("safe_tool")
        def fn():
            return 42
        assert fn() == 42
    finally:
        # Restore
        if original is not None:
            sys.modules["langsmith"] = original


# ════════════════════════════════════════════
# 2. With a key — check that traceable is called (MOCK)
# ════════════════════════════════════════════

def test_instrument_with_key_calls_traceable_once(monkeypatch):
    """With LANGCHAIN_API_KEY, langsmith.traceable is called exactly once."""
    monkeypatch.setenv("LANGCHAIN_API_KEY", "fake-key-for-test")

    mock_traceable = MagicMock(side_effect=lambda **kwargs: (lambda fn: fn))

    with patch.dict("sys.modules", {"langsmith": MagicMock(traceable=mock_traceable)}):
        import harness
        importlib.reload(harness)

        def detect():
            return []

        harness.instrument("nplus1")(detect)

    mock_traceable.assert_called_once_with(name="nplus1", run_type="tool")


def test_instrument_with_key_passes_run_type(monkeypatch):
    """The run_type argument is passed to traceable unchanged."""
    monkeypatch.setenv("LANGCHAIN_API_KEY", "fake-key-for-test")

    mock_traceable = MagicMock(side_effect=lambda **kwargs: (lambda fn: fn))

    with patch.dict("sys.modules", {"langsmith": MagicMock(traceable=mock_traceable)}):
        import harness
        importlib.reload(harness)

        @harness.instrument("memory_leak_llm", "llm")
        def _llm_call(prompt):
            return "ok"

    mock_traceable.assert_called_once_with(name="memory_leak_llm", run_type="llm")


def test_instrument_with_key_wraps_and_calls_original(monkeypatch):
    """The original function also runs when there is a key."""
    monkeypatch.setenv("LANGCHAIN_API_KEY", "fake-key-for-test")

    called = {"n": 0}

    def passthrough(**kwargs):
        """Identity wrapper that takes fn and returns it unchanged, like traceable."""
        def inner(fn):
            return fn
        return inner

    mock_traceable = MagicMock(side_effect=passthrough)

    with patch.dict("sys.modules", {"langsmith": MagicMock(traceable=mock_traceable)}):
        import harness
        importlib.reload(harness)

        @harness.instrument("my_tool")
        def my_fn(x):
            called["n"] += 1
            return x + 1

    assert my_fn(10) == 11
    assert called["n"] == 1


# ════════════════════════════════════════════
# 3. Check that @instrument is attached to the detectors
# ════════════════════════════════════════════

def test_decorated_detectors_importable(monkeypatch):
    """Detectors with @instrument import normally even without a key."""
    monkeypatch.delenv("LANGCHAIN_API_KEY", raising=False)

    import importlib
    for mod_name in [
        "performance.nplus1",
        "performance.complexity",
        "test_verification.coverage",
        "test_verification.missing_funcs",
        "test_verification.edge_cases",
        "performance.memory_leak",
        "main",
    ]:
        mod = importlib.import_module(mod_name)
        importlib.reload(mod)  # Apply the environment variable change
        assert mod is not None, f"{mod_name} import failed"
