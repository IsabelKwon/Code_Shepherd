"""Agent Harness — unified LangSmith + PostgreSQL execution tracer.

Every agent runs through this Harness.
- Sends traces to LangSmith automatically (based on LANGCHAIN_* environment variables)
- Records start/end in the PostgreSQL agent_traces table (SQLAlchemy async)
- Enforces a timeout (AGENT_TIMEOUT_SECONDS, default 30 seconds)
- On failure, records to the DB and propagates the exception (never swallows it)

==========================================================================
Team-wide usage guide (applies to all of Module 0 ~ 5)
==========================================================================

[Required environment variables — .env file]

    LANGCHAIN_TRACING_V2=true
    LANGCHAIN_API_KEY=ls__xxxx
    LANGCHAIN_PROJECT=module{N}-{yourGitHubId}  # ⚠️ must include your GitHub ID
    POSTGRES_URL=postgresql+asyncpg://...

[Basic usage pattern (single agent)]

    from shared.trace import new_sub_trace
    from shared.harness import AgentHarness

    try:
        async with AgentHarness(
            trace_id=new_sub_trace(pr_trace_id, "my_agent"),
            agent_name="my_agent",
            db_session_factory=session_factory,
            task_id=state.get("task_id"),
        ) as harness:
            result = await harness.run(my_agent_graph.ainvoke, state)
    except asyncio.TimeoutError:
        return make_timeout_result("my_agent")  # handle outside the with block

[m0 document pipeline pattern]

    from shared.trace import DocPipelineStage, new_pipeline_trace
    from shared.harness import AgentHarness

    trace_id = new_pipeline_trace(DocPipelineStage.MARKDOWN_CONVERT, doc_id=doc_id)

    try:
        async with AgentHarness(
            trace_id=trace_id,
            agent_name="DocumentParserAgent",
            db_session_factory=session_factory,
            doc_id=doc_id,
        ) as harness:
            result = await harness.run(graph.ainvoke, state)
    except asyncio.TimeoutError:
        return make_timeout_result("DocumentParserAgent")

[m2/m3 parallel agent pattern]

    from shared.harness import run_parallel_agents

    results = await run_parallel_agents(
        agents=[
            ("static_analysis", sa_graph.ainvoke, (state,), {}),
            ("security_scan",   ss_graph.ainvoke, (state,), {}),
        ],
        db_session_factory=session_factory,
        pr_trace_id=pr_trace,
        task_id=state["task_id"],
    )

[Cautions]
- If you omit the GitHub ID from LANGCHAIN_PROJECT, teammates' traces get mixed together.
- TimeoutError must be caught outside the AgentHarness with block.
  If caught inside, __aexit__ treats it as success and records 'success' in agent_traces.
==========================================================================
"""

from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from shared.trace import new_sub_trace, trace_metadata

logger = logging.getLogger(__name__)

AGENT_TIMEOUT_SECONDS = int(os.getenv("AGENT_TIMEOUT_SECONDS", "30"))


# ---------------------------------------------------------------------------
# AgentHarness
# ---------------------------------------------------------------------------

class AgentHarness:
    """async context manager that wraps a single agent run.

    On entering the with block, UPSERT status='running' into agent_traces.
    On leaving the with block, UPDATE status to 'success' or 'fail'.
    LangSmith is enabled automatically by the LANGCHAIN_TRACING_V2 environment variable.
    """

    def __init__(
        self,
        trace_id: str,
        agent_name: str,
        db_session_factory: async_sessionmaker[AsyncSession],
        doc_id: UUID | None = None,
        task_id: str | None = None,
        langsmith_project: str | None = None,
        timeout: int | None = None,
    ) -> None:
        self.trace_id = trace_id
        self.agent_name = agent_name
        self.db_session_factory = db_session_factory
        self.doc_id = doc_id
        self.task_id = task_id
        self.project = langsmith_project or os.getenv(
            "LANGCHAIN_PROJECT", "onboarding-platform"
        )
        self.timeout = timeout if timeout is not None else AGENT_TIMEOUT_SECONDS
        self._started_at: datetime | None = None

    async def __aenter__(self) -> "AgentHarness":
        self._started_at = datetime.now(timezone.utc)
        await self._upsert_trace(status="running")
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> bool:
        ended_at = datetime.now(timezone.utc)
        execution_ms = int(
            (ended_at - self._started_at).total_seconds() * 1000
        )

        if exc_type is None:
            await self._upsert_trace(
                status="success",
                ended_at=ended_at,
                execution_ms=execution_ms,
            )
        else:
            error_msg = f"{exc_type.__name__}: {exc_val}"
            await self._upsert_trace(
                status="fail",
                ended_at=ended_at,
                execution_ms=execution_ms,
                error_message=error_msg,
            )
            logger.error(
                "Agent execution failed",
                extra={
                    "trace_id": self.trace_id,
                    "agent_name": self.agent_name,
                    "error": error_msg,
                    "execution_ms": execution_ms,
                },
            )

        return False  # Do not swallow the exception — propagate it upward

    async def run(
        self,
        fn: Callable[..., Awaitable[Any]],
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        """Run an agent function with LangSmith tracing + timeout.

        fn may be either LangGraph graph.ainvoke or a regular async function.
        For LangGraph, trace_id is included automatically in config["metadata"].

        Raises:
            asyncio.TimeoutError: when the timeout is exceeded (handle outside the with block)
            Exception: exceptions inside fn propagate as-is
        """
        import inspect as _inspect
        _sig = _inspect.signature(fn)
        _params = _sig.parameters
        _has_var_kw = any(
            p.kind == _inspect.Parameter.VAR_KEYWORD for p in _params.values()
        )

        if "config" in _params or _has_var_kw:
            _meta = trace_metadata(
                self.trace_id,
                self.agent_name,
                str(self.doc_id) if self.doc_id else None,
            )
            _cfg = dict(kwargs.get("config") or {})
            _cfg["metadata"] = {**_meta, **(_cfg.get("metadata") or {})}
            kwargs["config"] = _cfg

        if not _has_var_kw:
            kwargs = {k: v for k, v in kwargs.items() if k in _params}

        try:
            return await asyncio.wait_for(
                fn(*args, **kwargs),
                timeout=self.timeout,
            )
        except asyncio.TimeoutError:
            logger.error(
                "Agent timed out",
                extra={
                    "trace_id": self.trace_id,
                    "agent_name": self.agent_name,
                    "timeout_seconds": self.timeout,
                },
            )
            raise

    async def _upsert_trace(
        self,
        status: str,
        ended_at: datetime | None = None,
        execution_ms: int | None = None,
        error_message: str | None = None,
    ) -> None:
        """UPSERT into the agent_traces table.

        A DB logging failure only leaves a warning and does not block the agent run.
        """
        try:
            async with self.db_session_factory() as session:
                await session.execute(
                    text("""
                        INSERT INTO agent_traces
                            (trace_id, task_id, agent_name, doc_id, status,
                             started_at, ended_at, execution_ms, error_message)
                        VALUES
                            (:trace_id, :task_id, :agent_name, :doc_id, :status,
                             :started_at, :ended_at, :execution_ms, :error_message)
                        ON CONFLICT (trace_id) DO UPDATE SET
                            status        = EXCLUDED.status,
                            ended_at      = EXCLUDED.ended_at,
                            execution_ms  = EXCLUDED.execution_ms,
                            error_message = EXCLUDED.error_message
                    """),
                    {
                        "trace_id": self.trace_id,
                        "task_id": self.task_id,
                        "agent_name": self.agent_name,
                        "doc_id": str(self.doc_id) if self.doc_id else None,
                        "status": status,
                        "started_at": self._started_at,
                        "ended_at": ended_at,
                        "execution_ms": execution_ms,
                        "error_message": error_message,
                    },
                )
                await session.commit()
        except Exception as e:
            logger.warning(
                "Failed to write agent_traces to the DB (the agent run continues)",
                extra={"trace_id": self.trace_id, "error": str(e)},
            )


# ---------------------------------------------------------------------------
# Build an empty result on timeout
# ---------------------------------------------------------------------------

def make_timeout_result(agent_name: str) -> dict:
    """Empty result in Output Contract format, returned on timeout.

    Lets the Evaluator (m4) continue its verdict even without this agent.
    """
    return {
        "task_id": "",
        "agent": agent_name,
        "issues": [],
        "summary": {"critical": 0, "major": 0, "minor": 0},
        "execution_ms": AGENT_TIMEOUT_SECONDS * 1000,
        "error": "timeout",
    }


# ---------------------------------------------------------------------------
# Run m2/m3 agents in parallel
# ---------------------------------------------------------------------------

async def run_parallel_agents(
    agents: list[tuple[str, Callable[..., Awaitable[dict]], tuple, dict]],
    db_session_factory: async_sessionmaker[AsyncSession],
    pr_trace_id: str,
    task_id: str | None = None,
) -> list[dict]:
    """Run a list of agents concurrently with asyncio.gather.

    Each agent is traced independently; on timeout/failure
    it is replaced with an empty result so the pipeline does not stop.

    Args:
        agents: [(agent_name, graph.ainvoke, args_tuple, kwargs_dict), ...]
        db_session_factory: SQLAlchemy async_sessionmaker
        pr_trace_id: parent trace_id for the PR (used to create sub_traces)
        task_id: key linking a unit of work — agent_traces.task_id

    Returns:
        List of Output Contract dicts
    """
    async def _run_one(
        agent_name: str,
        fn: Callable,
        args: tuple,
        kwargs: dict,
    ) -> dict:
        sub_trace = new_sub_trace(pr_trace_id, agent_name)
        try:
            async with AgentHarness(
                trace_id=sub_trace,
                agent_name=agent_name,
                db_session_factory=db_session_factory,
                task_id=task_id,
            ) as harness:
                return await harness.run(fn, *args, **kwargs)
        except asyncio.TimeoutError:
            return make_timeout_result(agent_name)
        except Exception as e:
            logger.error(
                f"{agent_name} failed, replaced with an empty result",
                extra={"sub_trace": sub_trace, "error": str(e)},
            )
            return {**make_timeout_result(agent_name), "error": str(e)}

    tasks = [_run_one(name, fn, args, kwargs) for name, fn, args, kwargs in agents]
    return list(await asyncio.gather(*tasks))
