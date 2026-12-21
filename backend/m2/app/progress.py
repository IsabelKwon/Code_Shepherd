"""m2 live pipeline progress — in-memory store.

The frontend (SecurityPage) polls it for per-stage progress and visualizes the pipeline
in real time. Progress is volatile, so it lives in a module-global dict instead of the DB (minimal implementation for the demo).

The stage keys (STAGE_KEYS) have the same order/names as STAGES in the frontend M2PipelineFlow.
"""

from __future__ import annotations

import threading
from typing import Any, Literal, TypedDict

StageStatus = Literal["pending", "running", "success", "fail"]

STAGE_KEYS: list[str] = ["run_tools", "vector_search", "llm_judge", "store"]


class StageState(TypedDict):
    key: str
    status: StageStatus
    ms: int | None


class ProgressState(TypedDict):
    status: Literal["running", "done", "error"]
    stages: list[StageState]
    result: dict[str, Any] | None
    error: str | None


# Cap to prevent build-up (the oldest entry is removed when exceeded)
_MAX_ENTRIES = 200

_lock = threading.Lock()
_store: dict[str, ProgressState] = {}


def start(task_id: str) -> None:
    """Initializes the progress for a task_id (running, all stages pending)."""
    with _lock:
        if len(_store) >= _MAX_ENTRIES:
            oldest = next(iter(_store))
            _store.pop(oldest, None)
        _store[task_id] = {
            "status": "running",
            "stages": [{"key": k, "status": "pending", "ms": None} for k in STAGE_KEYS],
            "result": None,
            "error": None,
        }


def set_stage(task_id: str, key: str, status: StageStatus, ms: int | None = None) -> None:
    """Updates a stage's status. If ms is given, also records the elapsed time (milliseconds)."""
    with _lock:
        st = _store.get(task_id)
        if not st:
            return
        for s in st["stages"]:
            if s["key"] == key:
                s["status"] = status
                if ms is not None:
                    s["ms"] = ms
                break


def finish(task_id: str, result: dict[str, Any]) -> None:
    """Analysis complete — status=done, stores the result summary."""
    with _lock:
        st = _store.get(task_id)
        if not st:
            return
        st["status"] = "done"
        st["result"] = result


def fail(task_id: str, msg: str) -> None:
    """Analysis failed — status=error, stores the message."""
    with _lock:
        st = _store.get(task_id)
        if not st:
            return
        st["status"] = "error"
        st["error"] = msg


def get(task_id: str) -> ProgressState | None:
    """Returns the progress. None if there is none."""
    with _lock:
        return _store.get(task_id)
