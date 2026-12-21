"""LangGraph 1.2.4 official syntax reference — use only the syntax in this file (avoids version traps).

Verify by running: `.venv\\Scripts\\python examples\\langgraph_reference.py` → prints OK for all 3 examples.
Do not use syntax from other versions (0.x blogs/APIs from memory). If a pattern that is not here is needed, first add and
verify a runnable example in this file, then use it.

Examples:
  A) Linear graph — D2 pipeline skeleton (StateGraph / add_node / add_edge / START / END)
  B) Command routing — the exact proceed/requery(once)/gap branching pattern of ③ check_sufficiency
  C) interrupt()/Command(resume=...) — human-in-the-loop (requires a checkpointer)
"""
from __future__ import annotations

from typing import Literal, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


# ── A) Linear graph (D2 ⓪→⑤ skeleton) ────────────────────────────────────

class LinearState(TypedDict, total=False):
    text: str
    steps: list[str]


def step_a(state: LinearState) -> dict:
    # A node returns only a "dict of changes" (it does not return the whole state)
    return {"steps": state.get("steps", []) + ["a"]}


def step_b(state: LinearState) -> dict:
    return {"steps": state["steps"] + ["b"]}


def build_linear():
    builder = StateGraph(LinearState)
    builder.add_node("a", step_a)
    builder.add_node("b", step_b)
    builder.add_edge(START, "a")
    builder.add_edge("a", "b")
    builder.add_edge("b", END)
    return builder.compile()


# ── B) Command routing — ③ check_sufficiency branching pattern ──────────

class RouteState(TypedDict, total=False):
    chunks: list[str]
    requery_count: int        # At most 1 in total across the pipeline (same as contracts.ReviewState)
    route_log: list[str]


def retrieve(state: RouteState) -> dict:
    # Simulates the scenario where the re-query gets results the second time
    found = ["chunk-1"] if state.get("requery_count", 0) > 0 else []
    return {"chunks": found, "route_log": state.get("route_log", []) + ["retrieve"]}


def check_sufficiency(state: RouteState) -> Command[Literal["retrieve", "judge", "gap"]]:
    """Updates the state and routes in one step with Command(update=..., goto=...).

    This pattern is the standard instead of add_conditional_edges (counter update and branching are atomic).
    """
    log = state.get("route_log", []) + ["check"]
    if state.get("chunks"):
        return Command(update={"route_log": log}, goto="judge")
    if state.get("requery_count", 0) < 1:                      # At most 1 re-query
        return Command(
            update={"requery_count": state.get("requery_count", 0) + 1, "route_log": log},
            goto="retrieve",
        )
    return Command(update={"route_log": log}, goto="gap")


def judge(state: RouteState) -> dict:
    return {"route_log": state["route_log"] + ["judge"]}


def gap(state: RouteState) -> dict:
    return {"route_log": state["route_log"] + ["gap"]}


def build_router():
    builder = StateGraph(RouteState)
    builder.add_node("retrieve", retrieve)
    builder.add_node("check", check_sufficiency)   # Node that returns a Command — no need to register an outgoing edge
    builder.add_node("judge", judge)
    builder.add_node("gap", gap)
    builder.add_edge(START, "retrieve")
    builder.add_edge("retrieve", "check")
    builder.add_edge("judge", END)
    builder.add_edge("gap", END)
    return builder.compile()


# ── C) interrupt() + Command(resume=...) — human-in-the-loop ────────────

class HilState(TypedDict, total=False):
    draft: str
    approved: str


def ask_human(state: HilState) -> dict:
    # interrupt() stops the graph and throws the payload outside.
    # On resume, the value of Command(resume=value) becomes the return value of interrupt().
    answer = interrupt({"question": "이 코멘트 승인?", "draft": state["draft"]})
    return {"approved": answer}


def build_hil():
    builder = StateGraph(HilState)
    builder.add_node("ask_human", ask_human)
    builder.add_edge(START, "ask_human")
    builder.add_edge("ask_human", END)
    # interrupt requires a checkpointer + a thread_id config in invoke
    return builder.compile(checkpointer=InMemorySaver())


# ── run checks ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    # A
    out = build_linear().invoke({"text": "hi"})
    assert out["steps"] == ["a", "b"], out
    print("A) linear OK:", out["steps"])

    # B — first search is empty → requery once → success → judge (not gap)
    out = build_router().invoke({})
    assert out["requery_count"] == 1, out
    assert out["route_log"] == ["retrieve", "check", "retrieve", "check", "judge"], out
    print("B) command routing OK:", out["route_log"])

    # C — interrupt raised → check __interrupt__ → resume
    graph = build_hil()
    config = {"configurable": {"thread_id": "demo-1"}}
    out = graph.invoke({"draft": "LGTM"}, config)
    assert "__interrupt__" in out, out
    print("C) interrupted with payload:", out["__interrupt__"][0].value["question"])
    out = graph.invoke(Command(resume="approve"), config)
    assert out["approved"] == "approve", out
    print("C) resume OK:", out["approved"])

    print("\nAll OK: this syntax is the LangGraph reference for this repo (langgraph==1.2.4)")
