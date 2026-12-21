"""LangGraph assembly — 6 nodes + the ③ conditional branch + execution trace

Syntax reference: examples/langgraph_reference.py pattern A (linear) + B (Command routing).
D3: ③ check_sufficiency branches 3 ways with Command(goto=...).
  proceed    → judge → compose_comment → END
  requery    → retrieve (loop, at most once)
  gap_report → compose_comment → END
Do not register outgoing edges for a node that returns a Command (reference.py §B rule).

D5: the _traced wrapper accumulates each node's execution record (step, summary, ms, success) in a contextvar.
It does not touch State (contracts — frozen). This is extra information exposed only through
run_review_traced(); in a requery loop, retrieve and ③ are recorded twice (exactly the real flow).
"""
from __future__ import annotations

import functools
import time
from collections.abc import Callable
from contextvars import ContextVar

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from contracts import ReviewInput, ReviewOutput, ReviewState
from src.nodes.assemble_input import assemble_input
from src.nodes.check_sufficiency import check_sufficiency
from src.nodes.compose_comment import compose_comment
from src.nodes.extract_concepts import extract_concepts
from src.nodes.judge import judge
from src.nodes.retrieve import retrieve

# Set by run_review_traced — if not set (None), runs without recording a trace (zero overhead)
_trace_var: ContextVar[list | None] = ContextVar("dev3_trace", default=None)
# For SSE streaming — emit callback called per node (passed by the asyncio.to_thread context copy)
_emit_var: ContextVar[Callable | None] = ContextVar("dev3_emit", default=None)

_NODE_LABELS: dict[str, str] = {
    "assemble_input": "⓪ 입력 수집",
    "extract_concepts": "① 개념 추출",
    "retrieve": "② KMS 검색",
    "check_sufficiency": "③ 충분성 판단",
    "judge": "④ 규칙 판정",
    "compose_comment": "⑤ 코멘트 생성",
}


def _summarize(node: str, update: dict) -> str:
    """The one key line from a node's output (State update) — uses only existing data, no extra LLM calls."""
    if node == "assemble_input":
        return f"pr_context {len(update.get('pr_context', ''))}자"
    if node == "extract_concepts":
        return (f"개념 {len(update.get('concepts', []))}개 · "
                f"질의 {len(update.get('queries', []))}개")
    if node == "retrieve":
        chunks = update.get("chunks", [])
        rule_ids = sorted({c.rule_id for c in chunks})
        return f"청크 {len(chunks)}개 ({', '.join(rule_ids) if rule_ids else '없음'})"
    if node == "check_sufficiency":
        return f"route={update.get('route', '?')}"
    if node == "judge":
        findings = update.get("findings", [])
        violations = sum(1 for f in findings if f.verdict == "violation")
        return f"findings {len(findings)}건 (violation {violations})"
    if node == "compose_comment":
        if update.get("gap_report"):
            return "지침공백 리포트 + 신규 지침 제안"
        return f"코멘트 {len(update.get('comment_md', ''))}자"
    return ""


def _traced(name: str, fn):
    """Wrapper that records node execution. functools.wraps keeps the return type annotation
    (Command[Literal[...]] of ③), so LangGraph routing validation still works."""
    @functools.wraps(fn)
    def wrapper(state):
        trace = _trace_var.get()
        emit = _emit_var.get()
        t0 = time.perf_counter()
        if emit is not None:
            emit({"type": "node_start", "node": name, "label": _NODE_LABELS.get(name, name)})
        try:
            result = fn(state)
        except Exception as exc:
            entry = {
                "type": "node_done",
                "node": name, "label": _NODE_LABELS.get(name, name),
                "ms": int((time.perf_counter() - t0) * 1000),
                "summary": f"{type(exc).__name__}: {exc}", "ok": False,
            }
            if trace is not None:
                trace.append({k: v for k, v in entry.items() if k != "type"})
            if emit is not None:
                emit(entry)
            raise
        update = result.update if isinstance(result, Command) else (result or {})
        entry = {
            "type": "node_done",
            "node": name, "label": _NODE_LABELS.get(name, name),
            "ms": int((time.perf_counter() - t0) * 1000),
            "summary": _summarize(name, update or {}), "ok": True,
        }
        if trace is not None:
            trace.append({k: v for k, v in entry.items() if k != "type"})
        if emit is not None:
            emit(entry)
        return result
    return wrapper


def build_graph():
    builder = StateGraph(ReviewState)

    builder.add_node("assemble_input", _traced("assemble_input", assemble_input))
    builder.add_node("extract_concepts", _traced("extract_concepts", extract_concepts))
    builder.add_node("retrieve", _traced("retrieve", retrieve))
    builder.add_node("check_sufficiency", _traced("check_sufficiency", check_sufficiency))  # Returns a Command — no outgoing edge
    builder.add_node("judge", _traced("judge", judge))
    builder.add_node("compose_comment", _traced("compose_comment", compose_comment))

    builder.add_edge(START, "assemble_input")
    builder.add_edge("assemble_input", "extract_concepts")
    builder.add_edge("extract_concepts", "retrieve")
    builder.add_edge("retrieve", "check_sufficiency")
    # check_sufficiency → judge / retrieve / compose_comment (decided dynamically by Command)
    builder.add_edge("judge", "compose_comment")
    builder.add_edge("compose_comment", END)

    return builder.compile()


_app = None


def run_review_traced(
    inp: ReviewInput, emit_fn: Callable | None = None
) -> tuple[ReviewOutput, list[dict], dict]:
    """run_review + node execution trace + RAGAS quality scores. For the http_adapter and Streamlit timelines.

    emit_fn: callback (dict) called for each node event — for SSE streaming.
             It runs in asyncio.to_thread, so it must be implemented thread-safe.
    """
    from src.ragas_eval import evaluate_ragas

    global _app
    if _app is None:
        _app = build_graph()

    trace: list[dict] = []
    trace_token = _trace_var.set(trace)
    emit_token = _emit_var.set(emit_fn)
    try:
        state = _app.invoke({
            "diff": inp.diff,
            "file_paths": inp.file_paths,
            "repo_meta": inp.repo_meta,
        })
    finally:
        _trace_var.reset(trace_token)
        _emit_var.reset(emit_token)

    output = ReviewOutput(
        findings=state.get("findings", []),
        comment_md=state.get("comment_md", ""),
        gap_report=state.get("gap_report"),
    )

    question = " ".join(state.get("queries", [])[:2]) or inp.diff[:300]
    answer = state.get("comment_md", "")
    contexts = [c.text for c in (state.get("chunks") or []) if hasattr(c, "text")]
    ragas_scores = evaluate_ragas(question, answer, contexts)

    return output, trace, ragas_scores


def run_review(inp: ReviewInput) -> ReviewOutput:
    """Single entry point called by the adapters (webhook/Streamlit/harness) — the contract does not change."""
    return run_review_traced(inp)[0]
