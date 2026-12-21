"""LangSmith instrumentation infrastructure — the instrument decorator.

LANGCHAIN_API_KEY environment variable:
  missing → no-op (returns the original function, no import failure)
  present → wrapped with langsmith.traceable

lazy import: never fails at import time, even where langsmith is not installed.
"""
from __future__ import annotations

import os


def instrument(name: str, run_type: str = "tool"):
    """Wraps a detector/LLM call in a LangSmith run. Returns the original function without a key.

    task_id, scan_id and pr_id are inherited automatically from the parent run context of main.run().
    (The decorator is applied at definition time → runtime values cannot be injected directly)
    """
    def deco(fn):
        if not os.getenv("LANGCHAIN_API_KEY"):
            return fn
        try:
            from langsmith import traceable  # lazy import — even if not installed, never reached without a key
        except ImportError:
            return fn
        return traceable(name=name, run_type=run_type)(fn)
    return deco
