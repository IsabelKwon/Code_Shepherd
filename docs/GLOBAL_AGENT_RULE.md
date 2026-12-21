# GLOBAL_AGENT_RULE.md — Mandatory Rules for the Whole Team

**Version**: v1.0 | **Scope**: everyone on Module 0~5 | **Date**: 2026-06-04  
**Every rule in this document is mandatory, not optional. There are no exceptions.**

---

## §1. Agent Design Principles

### 1-1. Agent / Tool / Workflow

| Type | Definition | Examples |
|------|------|------|
| **Tool** | A single deterministic function. No LLM. Fixed input → output. | `_chunk_text()`, `_validate_schema()`, `pgvector_search()` |
| **LLM Node** | A single LLM call. No loop. Output is validated, then passed to the next step. | `_extract_metadata()`, `_classify_intent()` |
| **Agent** | Tool + LLM + repetition (Retry/Loop) + branching (Conditional). | `stage2_validate_agent`, `orchestrator` |
| **Workflow** | A pipeline that connects several Agents with a LangGraph StateGraph. | KMS document pipeline (Stage 1~6) |

### 1-2. Conditions for Being an Agent (an Agent if 2 or more are met)

```
□ Does it selectively call 2 or more Tools?
□ Does it evaluate output quality and retry?
□ Does it branch to different paths depending on conditions (Conditional Edge)?
□ Does it decide whether HITL is needed?
```

0~1 conditions: implement as a **Tool or LLM Node**.
2 or more conditions: **Agent** (implemented with a LangGraph StateGraph).

### 1-3. Difference Between a Single LLM Call and an Agent

```python
# ❌ Wrong pattern — calling a plain LLM call an "Agent" without a StateGraph
async def my_agent(state):
    result = await llm.invoke(prompt)
    return {"output": result}

# ✅ Right pattern — a StateGraph when there are tools + repetition + branching
graph = StateGraph(MyState)
graph.add_node("evaluate", evaluate_node)
graph.add_node("fix",      fix_node)
graph.add_conditional_edges("evaluate", route_fn, {"pass": END, "retry": "fix"})
```

---

## §2. Clean Architecture Rules

### 2-1. Layer Definitions

```
[Presentation Layer]    FastAPI routers, webhook handlers
[Application Layer]     Agent logic, LangGraph graphs, use cases
[Domain Layer]          Pydantic models, business rules, entity definitions
[Infrastructure Layer]  DB access, external API clients, storage implementations
```

### 2-2. Dependency Direction (Only This Direction Is Allowed)

```
Presentation → Application → Domain ← Infrastructure
                                 ↑
                         (referenced only through interfaces)
```

### 2-3. Responsibilities per Layer

| Layer | Allowed | Not allowed |
|--------|-------------|----------------|
| Presentation | Receiving webhooks, serializing HTTP responses | Business logic, direct DB access |
| Application | Agent logic, module routing, state management | Writing SQL directly, calling external APIs directly |
| Domain | Pydantic model definitions, validation rules | Importing external dependencies |
| Infrastructure | DB queries, API clients | Business decisions |

### 2-4. Prohibited

```python
# ❌ Business logic in a FastAPI router
@app.post("/webhook")
async def webhook(payload: dict):
    if payload["critical"] >= 1:        # ← business logic is in the router
        await slack_notify(...)

# ❌ SQL exposed directly in Agent code
async def analyze(state):
    rows = await conn.fetch("SELECT * FROM users WHERE ...")  # ← direct access without a Repository

# ❌ External dependency in a domain model
from anthropic import Anthropic          # ← infrastructure import in the Domain layer
class Document(BaseModel):
    client: Anthropic                   # ← never do this
```

---

## §3. LangGraph StateGraph Rules

### 3-1. Using the Common State Is Required

**Every module works from `PlatformState` in `src/common/state.py`.**  
Module-specific extra fields are allowed, but common fields are never redefined.

```python
# ✅ Right pattern
from common.state import PlatformState

class Module2State(PlatformState):   # inherits PlatformState
    static_analysis_raw: str         # extra field only for Module 2

# ❌ Wrong pattern — redefining a common field
class Module2State(TypedDict):
    task_id: str                     # risk of conflict with PlatformState
```

### 3-2. Orchestrator Routing Criteria

```python
# Module 1 routes by State.request_type
def route_by_request_type(state: PlatformState) -> str:
    if state["request_type"] == RequestType.PR_REVIEW:
        return "parallel_analysis"     # Module 2 + 3 asyncio.gather
    elif state["request_type"] == RequestType.KMS_QUERY:
        return "kms_search"            # Module 0 pgVector search
    return "end"
```

### 3-3. When to Use Conditional Edges

| Situation | Edge type |
|------|-----------|
| Always moves to the next node | `graph.add_edge(A, B)` |
| Different node depending on a condition | `graph.add_conditional_edges(A, route_fn, {…})` |
| End/continue depending on the verdict | Branch to `END` with a Conditional Edge |

### 3-4. Retry / HITL Branching Criteria

```python
def route_after_validate(state) -> str:
    if state["validation_result"] == "pass":
        return "next_stage"
    if state["retry_count"] >= MAX_RETRY:
        return "hitl"               # add to the HITL queue
    return "fix_and_retry"          # retry after increasing retry_count
```

---

## §4. Agent Input / Output Contract

**Every Agent output must include the fields below. Fields cannot be removed.**

```python
# AgentResult from src/common/contracts.py must be used
{
    "task_id":          "uuid",               # unique ID of the unit of work (created by Module 1)
    "trace_id":         "trc_0001_3a9f1c2b",  # LangSmith + DB trace ID
    "agent_name":       "StaticAnalysisAgent",
    "module_id":        "module_2",
    "status":           "success | fail | hitl_pending | escalated",
    "issues":           [...],                # list of IssueItem
    "summary":          {"critical": 0, "major": 2, "minor": 5},
    "validation_result":"pass | fail | skip",
    "execution_ms":     1200,
    "next_agent":       "module_4 | null"
}
```

**Fields can be added, but these 10 fields must always exist.**

---

## §5. 3-Step Validation Rules

**Every Agent runs 3 validation steps before passing its output to the next stage.**

### Step 1: Pydantic Schema Validation

```python
from common.contracts import AgentResult

try:
    validated = AgentResult(**raw_output)
except ValidationError as e:
    # step 1 failed → fail immediately, no retry
    return {"status": "fail", "error_message": f"schema_error: {e}"}
```

**Purpose**: check that fields exist, types match and required values are present.  
**On failure**: `status: fail` immediately without a retry → recorded in `agent_traces`.

### Step 2: Business Rule Validation

```python
def validate_business_rules(result: AgentResult) -> bool:
    # example: if there is a Critical issue, verdict must be escalate
    if result.summary.critical >= 1 and result.next_agent != "escalate":
        return False
    # example: execution_ms of 0 is abnormal
    if result.execution_ms <= 0:
        return False
    return True
```

**Purpose**: check for domain rule violations.  
**On failure**: increase `retry_count` → HITL once the maximum is exceeded.

### Step 3: Validation Agent / Validation Function

```python
# When there is a separate validation Agent, as in Stage 5b
async def metadata_validate(state):
    score = await _evaluate_metadata_quality(state["metadata"])
    if score < THRESHOLD:
        return {"validation_result": "fail", "hitl_required": True}
    return {"validation_result": "pass"}
```

**Purpose**: evaluate LLM output quality, check structural completeness.  
**On failure**: quality_score below the bar → added to the HITL queue.

---

## §6. Pydantic Rules

### 6-1. Every Input / Output Must Be a Pydantic BaseModel

```python
# ❌ returning a dict directly
return {"task_id": task_id, "issues": []}

# ✅ using a Pydantic model
from common.contracts import AgentResult
return AgentResult(task_id=task_id, issues=[]).model_dump()
```

### 6-2. Do Not Overuse Optional

```python
# ❌ declaring every field as Optional
class MyOutput(BaseModel):
    task_id: Optional[str] = None
    issues: Optional[list] = None

# ✅ Optional only for fields that can really be missing
class MyOutput(BaseModel):
    task_id: str                        # always present
    issues: List[IssueItem]             # always present (an empty list is OK)
    error_message: Optional[str] = None # present only on failure
```

### 6-3. Enums Are Required

```python
# ❌ using string literals directly
status = "success"

# ✅ using an Enum
from common.state import AgentStatus
status = AgentStatus.SUCCESS
```

### 6-4. Fail on Type Mismatch

```python
model_config = ConfigDict(strict=True)  # no implicit type conversion
```

---

## §7. LangSmith Trace Rules

### 7-1. Environment Variables Are Required

```bash
LANGCHAIN_TRACING_V2=true
LANGCHAIN_API_KEY=ls__xxxx
# ⚠️ Must include the module name + GitHub ID. Otherwise teammates' traces get mixed up.
# e.g. module1-alice, module2-bob
LANGCHAIN_PROJECT=module{N}-{yourGitHubId}
```

### 7-2. Wrap Every Agent Call in AgentHarness

```python
from common.harness import AgentHarness
from common.trace import new_pipeline_trace, DocPipelineStage

# ❌ direct ainvoke
result = await my_graph.ainvoke(state)

# ✅ wrapped in AgentHarness
trace_id = new_pipeline_trace(DocPipelineStage.MARKDOWN_CONVERT, doc_id=doc_id)
async with AgentHarness(trace_id=trace_id, agent_name="MyAgent", db_pool=pool) as h:
    result = await h.run(my_graph.ainvoke, state)
```

### 7-3. Required Record Items

Every trace must include these 4 fields.

```python
# injected into the LangGraph config metadata automatically (handled by AgentHarness)
{
    "trace_id":   "trc_0001_3a9f1c2b",
    "task_id":    "uuid | null",
    "module_id":  "module_2",
    "agent_name": "StaticAnalysisAgent"
}
```

### 7-4. Timeout Handling — Where to Put try/except

```python
# ✅ Right pattern — handle TimeoutError outside the with block
try:
    async with AgentHarness(...) as harness:
        return await harness.run(fn, *args)
except asyncio.TimeoutError:
    return make_timeout_result(agent_name)  # status='fail' is recorded automatically

# ❌ Wrong pattern — catching it inside the with block records status='success'
async with AgentHarness(...) as harness:
    try:
        return await harness.run(fn, *args)
    except asyncio.TimeoutError:            # __aexit__ treats it as a success
        return make_timeout_result(agent_name)
```

---

## §8. Harness Evaluation Rules

### 8-1. Minimum Test Cases per Module

Every module must cover the following cases with unit tests.

| Case | Description |
|--------|------|
| **Normal case** | Valid input → returns a normal Output Contract |
| **Failure case** | Bad input → records `status: fail` + `error_message` |
| **Edge case** | Empty list, maximum length, null values, etc. |
| **Timeout case** | Over 30 seconds → returns `make_timeout_result()` |
| **HITL case** | Below the quality/score bar → returns `status: hitl_pending` |

### 8-2. Unit Tests Are Mock-Based (Pass Without a DB/LLM)

```python
@pytest.fixture
def mock_db_pool():
    with patch("module_2.static_analysis.get_pool") as m:
        yield AsyncMock()

async def test_static_analysis_normal_case(mock_db_pool):
    result = await static_analysis(state=make_test_state(), db_pool=mock_db_pool)
    assert result["status"] == "success"
    assert "task_id" in result
```

### 8-3. Evaluation Metrics

| Metric | Bar |
|------|------|
| Unit test coverage | >= 80% (per module) |
| Normal/failure/edge cases | At least 1 each |
| Passes without real services | pytest passes without a real DB/LLM connection |

---

## §9. HITL Rules

### 9-1. Conditions for Switching to Human Review

| Condition | Threshold | Handling |
|------|--------|------|
| Markdown quality score | < 0.8 | Add to the HITL queue, stop automatic progress |
| Table/image structure lost | When it happens | Add to the HITL queue |
| Chunk length above/below the limits | When it happens | Add to the HITL queue |
| Critical security issue | >= 1 | Escalate to Slack immediately |
| Number of rework requests | > 3 | Ask a senior to step in directly |
| Agent retries used up | When it happens | Add to the HITL queue |

### 9-2. HITL Code Pattern

```python
if hitl_required:
    await hitl_queue.enqueue({
        "doc_id": doc_id,
        "reason": issues,
        "quality_score": score,
        "agent_name": agent_name,
        "status": "hitl_pending"
    })
    return {"status": "hitl_pending", "validated_markdown": None}
```

### 9-3. Auto-Merge Is Strictly Prohibited

**A human always gives the final senior approval.**  
Never write logic anywhere in the code that merges a PR automatically.

---

## §10. Retry Rules

### 10-1. Maximum Number of Retries

```python
# adjustable with environment variables (follow the defaults)
MAX_RETRY_KMS_STAGE2   = int(os.getenv("STAGE2_MAX_FIX_ATTEMPTS", "2"))
MAX_RETRY_AGENT_DEFAULT = int(os.getenv("AGENT_MAX_RETRY", "3"))
```

### 10-2. Retryable Errors

```python
RETRYABLE_ERRORS = (
    asyncio.TimeoutError,           # temporary timeout
    json.JSONDecodeError,           # failed to parse the LLM response (retry only once)
    asyncpg.TooManyConnectionsError, # DB connection overload
    # HTTP 5xx (temporary external API error)
)
```

### 10-3. Non-Retryable Errors

```python
NON_RETRYABLE_ERRORS = (
    ValidationError,       # Pydantic schema error — a code bug
    PermissionError,       # permission error — a retry gives the same result
    # HTTP 4xx (client error — a problem with the input)
)
```

### 10-4. Handling Failure After Retries

```python
if retry_count >= MAX_RETRY:
    await agent_traces.record(status="fail", error_message=str(e))
    if is_hitl_eligible:
        return {"status": "hitl_pending"}
    return {"status": "fail", "error_message": "max_retry_exceeded"}
```

---

## §11. Logging Rules

**Every time an Agent starts/ends, record the 11 fields below in the `agent_traces` table.**

```python
# handled automatically by AgentHarness — nothing to implement
{
    "task_id":          "uuid | null",
    "trace_id":         "trc_0001_3a9f1c2b",
    "module_id":        "module_2",
    "agent_name":       "StaticAnalysisAgent",
    "status":           "running | success | fail | hitl_pending",
    "input_summary":    "PR #42, diff 1200 chars",      # summary, up to 500 characters
    "output_summary":   "critical:0, major:2, minor:5",  # summary, up to 500 characters
    "validation_result":"pass | fail | skip",
    "error_message":    "null | error message",
    "execution_ms":     1200,
    "started_at":       "ISO8601",
    "ended_at":         "ISO8601"
}
```

**Additional rules:**
- Record `input_summary` / `output_summary` after removing sensitive data (PII)
- Do not store raw LLM responses in logs (wasted tokens + security)
- A failed DB log only leaves a warning and never blocks the agent run

---

## §12. Error Handling Rules

### Handling by Error Type

| Error type | Handling | Examples |
|-----------|-----------|------|
| **Recoverable** | Retry (up to MAX_RETRY) | Timeout, LLM JSON parsing failure |
| **Non-recoverable** | Fail immediately + propagate upward | ValidationError, permission error |
| **Validation error** | Fail without a retry | Pydantic schema mismatch |
| **Tool error** | Empty result after 1 retry | External CLI tool failure |
| **External API error** | 429 → wait 60 seconds, retry once / 4xx → fail immediately | GitHub, Slack API |
| **DB error** | Only log and continue (when writing agent_traces fails) | PostgreSQL connection error |

### Do Not Swallow Errors

```python
# ❌ swallowing an exception
try:
    result = await agent.run(state)
except Exception:
    pass  # never do this

# ✅ record it, then propagate upward
try:
    result = await agent.run(state)
except Exception as e:
    await agent_traces.record(status="fail", error_message=str(e))
    raise   # the upper layer decides how to handle it
```

### Handling the GitHub API Rate Limit

```python
# 429: wait 60 seconds, then retry once
# 401/403: fail immediately + escalate to Slack
async def handle_github_error(e: GitHubError):
    if e.status == 429:
        await asyncio.sleep(60)
        return await retry_once()
    if e.status in (401, 403):
        await slack_notify(f"GitHub API authentication failed: {e}")
        raise
```

### Handling Slack API Failures

```python
# Ignore Slack notification failures — a failed notification must not block the whole pipeline
try:
    await slack_client.notify(message)
except Exception as e:
    logger.warning(f"Slack notification failed (ignored): {e}")
```

---

## Checklist (Before Merging a PR)

```
□ Does the Agent classification follow §1? (Tool/LLM/Agent)
□ Is the Clean Architecture dependency direction correct?
□ Are the common fields of PlatformState left unredefined?
□ Do all 10 Output Contract fields exist?
□ Are the 3 validation steps implemented?
□ Is every model a Pydantic BaseModel?
□ Does the LangSmith LANGCHAIN_PROJECT include your GitHub ID?
□ Is ainvoke never called directly without AgentHarness?
□ Is TimeoutError handled outside the with block?
□ Do the unit tests pass with mocks, without a DB/LLM?
□ Are the HITL conditions implemented?
□ Is there no auto-merge code?
□ Are no errors swallowed?
```
