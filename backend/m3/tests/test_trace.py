"""Node execution trace unit tests — _traced wrapper + run_review_traced (no LLM calls)."""
from __future__ import annotations

from typing import Literal

import pytest
from langgraph.types import Command

from contracts import Finding
from src import graph as graph_mod
from src.graph import _trace_var, _traced


@pytest.fixture
def trace_list():
    """Sets the trace list that the wrapper records into on the contextvar."""
    trace: list[dict] = []
    token = _trace_var.set(trace)
    yield trace
    _trace_var.reset(token)


def _make_finding(verdict: str = "violation") -> Finding:
    return Finding(
        rule_id="CONV-API-001", verdict=verdict, severity="Major",
        rule_quote="q", file="", evidence_lines=[], reasoning="r", fp_note=None,
    )


# ── nodes that return a dict ──────────────────────────────────────────────────

def test_traced_records_dict_node(trace_list):
    def fake_judge(state):
        return {"findings": [_make_finding(), _make_finding("no_violation")]}

    wrapped = _traced("judge", fake_judge)
    result = wrapped({})

    assert result["findings"][0].rule_id == "CONV-API-001"
    assert len(trace_list) == 1
    rec = trace_list[0]
    assert rec["node"] == "judge"
    assert rec["ok"] is True
    assert "2" in rec["summary"]          # 2 findings
    assert "violation 1" in rec["summary"]
    assert isinstance(rec["ms"], int)


# ── node that returns a Command (③) ───────────────────────────────────────────

def test_traced_records_command_node(trace_list):
    def fake_check(state) -> Command[Literal["judge"]]:
        return Command(update={"route": "proceed"}, goto="judge")

    wrapped = _traced("check_sufficiency", fake_check)
    result = wrapped({})

    assert isinstance(result, Command)    # Returns the Command unchanged (routing preserved)
    assert result.goto == "judge"
    assert trace_list[0]["summary"] == "route=proceed"


def test_traced_preserves_return_annotation():
    """functools.wraps must keep the Command[Literal[...]] return type
    so that LangGraph graph compilation (target validation) does not break."""
    def fake_check(state) -> Command[Literal["retrieve", "judge"]]:
        return Command(update={}, goto="judge")

    wrapped = _traced("check_sufficiency", fake_check)
    assert wrapped.__annotations__ == fake_check.__annotations__


# ── node that raises ──────────────────────────────────────────────────────────

def test_traced_records_failure_and_reraises(trace_list):
    def broken(state):
        raise ValueError("boom")

    wrapped = _traced("retrieve", broken)
    with pytest.raises(ValueError):
        wrapped({})

    rec = trace_list[0]
    assert rec["ok"] is False
    assert "ValueError" in rec["summary"]


# ── no-op when the contextvar is not set ──────────────────────────────────────

def test_traced_noop_without_context():
    """When called outside run_review_traced, it just works without recording."""
    wrapped = _traced("judge", lambda state: {"findings": []})
    assert wrapped({}) == {"findings": []}


# ── graph compilation (Command routing still valid with the trace wrapper) ────

def test_build_graph_compiles_with_traced_nodes():
    app = graph_mod.build_graph()
    node_names = set(app.get_graph().nodes)
    assert {"assemble_input", "extract_concepts", "retrieve",
            "check_sufficiency", "judge", "compose_comment"} <= node_names
