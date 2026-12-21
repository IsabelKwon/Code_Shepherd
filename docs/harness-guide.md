# Harness Quick Start Guide

> **Full Harness/LangSmith rules** → [`docs/GLOBAL_AGENT_RULE.md §7~8`](GLOBAL_AGENT_RULE.md)  
> **Trace ID scheme / timeout handling in detail** → [`CLAUDE.md §3`](../CLAUDE.md)

---

## Required Environment Variables

```bash
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=ls__xxxx
LANGCHAIN_PROJECT=module{N}-{yourGitHubId}   # GitHub ID required
```

---

## Basic AgentHarness Pattern

```python
from common.harness import AgentHarness

# Single agent
try:
    async with AgentHarness(
        agent_name="MyAgent",
        trace_id="pr_3a9f1c2b44e0",
        task_id=state["task_id"],
        db_pool=pool,
    ) as harness:
        result = await harness.run(my_agent_fn, state)
except asyncio.TimeoutError:
    return make_timeout_result("MyAgent")   # handled outside the with block
```

```python
from common.harness import run_parallel_agents

# Parallel agents (Module 2 + 3)
results = await run_parallel_agents(
    agents=[
        ("static_analysis", sa_graph.ainvoke, (state,), {}),
        ("security_scan",   ss_graph.ainvoke, (state,), {}),
    ],
    db_pool=pool,
    pr_trace_id=pr_trace,
    task_id=state["task_id"],
)
```

---

## Minimum Record to Attach to a PR

```
- trace_id:  (LangSmith trace URL or ID)
- score:     (quality score, omit if not applicable)
- status:    success | failed | hitl_required
```

---

## Checklist

```text
□ LANGCHAIN_PROJECT includes your GitHub ID
□ Every agent run is wrapped in AgentHarness
□ TimeoutError is handled outside the async with block
□ trace_id or LangSmith URL attached to the PR description
□ Harness recording also works in mock mode (USE_MOCK_LLM=true)
```
