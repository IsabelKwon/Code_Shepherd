# AGENT_STATE_SCHEMA.md — Common LangGraph State Schema

**Version**: v1.0 | **Location**: `src/common/state.py` | **Date**: 2026-06-04  
**Every module works from this State schema. Do not redefine it on your own.**

---

## 1. All State Fields

| Field | Type | Description | Example | Used by |
|------|------|------|------|-----------|
| `task_id` | `str` | Unique ID of a PR review. UUID v4. | `"550e8400-e29b-41d4-a716"` | Created by M1, read by M2~M4 |
| `trace_id` | `str` | LangSmith + DB trace ID | `"pr_3a9f1c2b44e0"` | Created by M1, passed to all modules |
| `request_type` | `RequestType` | Request type classification | `"pr_review"` | Classified by M1, M1 routing criterion |
| `module_id` | `str` | ID of the module currently processing | `"module_2"` | Each module records its own ID |
| `developer` | `DeveloperInfo` | PR author information | (see below) | Filled by M1, used by M4 for learning recommendations |
| `pr_context` | `PRContext \| None` | PR information (only for PR reviews) | (see below) | Filled by M1, read by M2/M3 |
| `kms_context` | `KMSContext \| None` | KMS search results | (see below) | Filled by M1, read by M2/M3/M4 |
| `analysis_results` | `List[AgentResult]` | Accumulated list of M2/M3 analysis results | `[{...}, {...}]` | Added by M2/M3, read by M4 |
| `issues` | `List[IssueItem]` | List of all issues (combined) | `[{severity: "Major"...}]` | Added by M2/M3, read by M4 |
| `validation_result` | `str \| None` | Validation result of the current step | `"pass"` | Filled by each module |
| `retry_count` | `int` | Number of retries in the current step | `0` | Increased by each module |
| `status` | `AgentStatus` | State of the whole pipeline | `"running"` | Updated by each module |
| `next_agent` | `str \| None` | Next module/node to run | `"module_4"` | Recorded by M1/M4 routing |
| `error_message` | `str \| None` | Message when an error occurs | `"timeout: 30s"` | Filled by the module that failed |

---

## 2. Sub-Models

### DeveloperInfo

| Field | Type | Description | Example |
|------|------|------|------|
| `user_id` | `str` | PostgreSQL `users.id` | `"usr_001"` |
| `github_id` | `str` | GitHub username | `"junior_dev_01"` |
| `skill_level` | `SkillLevel` | Developer level | `"junior"` |
| `tech_stack` | `List[str]` | Tech stack in use | `["python", "fastapi"]` |

### PRContext

| Field | Type | Description | Example |
|------|------|------|------|
| `pr_id` | `str` | GitHub PR number | `"42"` |
| `pr_diff` | `str` | Full unified diff | `"--- a/auth.py\n+++ b/auth.py\n..."` |
| `repo` | `str` | Full repository path | `"org/backend-service"` |
| `author_github_id` | `str` | GitHub ID of the PR author | `"junior_dev_01"` |

### KMSContext

| Field | Type | Description | Example |
|------|------|------|------|
| `architecture_docs` | `List[str]` | List of related chunk_ids | `["chunk-001", "chunk-002"]` |
| `coding_conventions` | `str` | Related coding convention text | `"Prevent N+1 queries: inside a for loop..."` |
| `previous_pr_issues` | `List[str]` | Issue patterns found in past PRs | `["N+1 query", "SQL injection"]` |

### IssueItem

| Field | Type | Description | Example |
|------|------|------|------|
| `severity` | `Severity` | Severity | `"Critical"` |
| `line` | `int` | Line number where it occurs | `42` |
| `file` | `str` | File path | `"src/auth.py"` |
| `message` | `str` | Issue description | `"SQL injection vulnerability found"` |
| `rule_id` | `str` | Rule ID | `"SEC-001"` |
| `suggestion` | `str` | Suggested fix | `"Use parameter binding"` |

### IssueSummary

| Field | Type | Description |
|------|------|------|
| `critical` | `int` | Number of Critical issues |
| `major` | `int` | Number of Major issues |
| `minor` | `int` | Number of Minor issues |

### AgentResult (Output Contract)

| Field | Type | Description |
|------|------|------|
| `task_id` | `str` | ID of the unit of work |
| `trace_id` | `str` | Trace ID |
| `agent_name` | `str` | Agent name |
| `module_id` | `str` | Module ID |
| `status` | `AgentStatus` | Run status |
| `issues` | `List[IssueItem]` | List of issues found |
| `summary` | `IssueSummary` | Issue counts |
| `validation_result` | `str` | `"pass \| fail \| skip"` |
| `execution_ms` | `int` | Run time (milliseconds) |
| `next_agent` | `str \| None` | Next agent |

---

## 3. Pydantic BaseModel Code (`src/common/state.py`)

> This is the actual implementation file. Use the code below as-is in `src/common/state.py`.

```python
"""
Common LangGraph State schema — the single source of truth shared by every module.

Every module works from PlatformState.
If a module needs its own fields, inherit from PlatformState,
but never redefine the common fields.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class RequestType(str, Enum):
    PR_REVIEW    = "pr_review"
    KMS_QUERY    = "kms_query"
    ONBOARDING   = "onboarding"
    ARCHITECTURE = "architecture"


class AgentStatus(str, Enum):
    RUNNING      = "running"
    SUCCESS      = "success"
    FAIL         = "fail"
    HITL_PENDING = "hitl_pending"
    ESCALATED    = "escalated"


class SkillLevel(str, Enum):
    JUNIOR = "junior"
    MID    = "mid"
    SENIOR = "senior"


class Severity(str, Enum):
    CRITICAL = "Critical"
    MAJOR    = "Major"
    MINOR    = "Minor"


class ValidationResult(str, Enum):
    PASS = "pass"
    FAIL = "fail"
    SKIP = "skip"


# ---------------------------------------------------------------------------
# Sub-models
# ---------------------------------------------------------------------------

class DeveloperInfo(BaseModel):
    model_config = ConfigDict(strict=True)

    user_id:      str
    github_id:    str
    skill_level:  SkillLevel
    tech_stack:   list[str] = Field(default_factory=list)


class PRContext(BaseModel):
    model_config = ConfigDict(strict=True)

    pr_id:            str
    pr_diff:          str
    repo:             str
    author_github_id: str


class KMSContext(BaseModel):
    model_config = ConfigDict(strict=True)

    architecture_docs:    list[str] = Field(default_factory=list)
    coding_conventions:   str       = ""
    previous_pr_issues:   list[str] = Field(default_factory=list)


class IssueItem(BaseModel):
    model_config = ConfigDict(strict=True)

    severity:   Severity
    line:       int
    file:       str
    message:    str
    rule_id:    str
    suggestion: str


class IssueSummary(BaseModel):
    model_config = ConfigDict(strict=True)

    critical: int = 0
    major:    int = 0
    minor:    int = 0


class AgentResult(BaseModel):
    """Output Contract — the output of every Agent follows this format."""

    model_config = ConfigDict(strict=True)

    task_id:          str
    trace_id:         str
    agent_name:       str
    module_id:        str
    status:           AgentStatus
    issues:           list[IssueItem]    = Field(default_factory=list)
    summary:          IssueSummary       = Field(default_factory=IssueSummary)
    validation_result: ValidationResult  = ValidationResult.SKIP
    execution_ms:     int
    next_agent:       Optional[str]      = None


# ---------------------------------------------------------------------------
# Common LangGraph State (TypedDict format — LangGraph compatible)
# ---------------------------------------------------------------------------

from typing import TypedDict


class PlatformState(TypedDict, total=False):
    """
    LangGraph State shared by every module.

    total=False: every field is optional. Each module fills only the fields it is responsible for.
    Module 1 sets the initial values, then the other modules add/update fields.

    Field responsibility:
        task_id, trace_id, request_type, developer, pr_context, kms_context
            → initialized by Module 1 (Orchestrator)
        analysis_results, issues
            → added by Modules 2/3 (parallel analysis)
        validation_result, retry_count, status, next_agent, error_message
            → each module records its own results
    """

    # initialized by Module 1
    task_id:      str
    trace_id:     str
    request_type: RequestType
    module_id:    str

    # filled by Module 1 (request parsing)
    developer:   DeveloperInfo
    pr_context:  PRContext            # only for PR reviews
    kms_context: KMSContext           # after the KMS search

    # filled by Modules 2/3 (accumulated parallel analysis results)
    analysis_results: list[AgentResult]
    issues:           list[IssueItem]

    # filled by each module
    validation_result: str            # "pass | fail | skip"
    retry_count:       int
    status:            AgentStatus
    next_agent:        str            # END if None
    error_message:     str            # on failure


# ---------------------------------------------------------------------------
# Example of extending the State per module
# ---------------------------------------------------------------------------

class Module2State(PlatformState, total=False):
    """Extra fields only for Module 2 (common fields must not be redefined)."""
    static_analysis_raw: str          # raw ESLint/Pylint output
    security_scan_raw:   str          # raw security scan output


class Module4State(PlatformState, total=False):
    """Extra fields only for Module 4."""
    verdict:            str           # "lgtm | rework | escalate"
    comment_body:       str           # GitHub comment in markdown
    learning_resources: list[dict]    # list of learning material
    onboarding_update:  dict          # data for updating the onboarding history
```

---

## 4. State Usage Patterns per Module

### Module 1 (Orchestrator) — Initializing the State

```python
def initialize_state(webhook_payload: dict, user: DeveloperInfo) -> PlatformState:
    from common.trace import new_pr_trace
    return {
        "task_id":      str(uuid4()),
        "trace_id":     new_pr_trace(),
        "request_type": RequestType.PR_REVIEW,
        "module_id":    "module_1",
        "developer":    user,
        "pr_context":   PRContext(
            pr_id=webhook_payload["number"],
            pr_diff=webhook_payload["diff"],
            repo=webhook_payload["repo"],
            author_github_id=webhook_payload["author"],
        ),
        "analysis_results": [],
        "issues":           [],
        "retry_count":      0,
        "status":           AgentStatus.RUNNING,
    }
```

### Module 2/3 (Analysis) — Adding Results to the State

```python
def add_analysis_result(state: PlatformState, result: AgentResult) -> dict:
    # LangGraph merges only the keys of the returned dict into the State
    return {
        "analysis_results": state.get("analysis_results", []) + [result],
        "issues":           state.get("issues", []) + result.issues,
        "module_id":        "module_2",
        "status":           result.status,
    }
```

### Module 4 (Evaluator) — Reading the State + Verdict

```python
def evaluate(state: PlatformState) -> dict:
    results = state.get("analysis_results", [])
    total_critical = sum(r.summary.critical for r in results)
    total_major    = sum(r.summary.major    for r in results)

    if total_critical >= 1:
        verdict = "escalate"
    elif total_major >= 3:
        verdict = "rework"
    else:
        verdict = "lgtm"

    return {
        "verdict":    verdict,
        "module_id":  "module_4",
        "status":     AgentStatus.SUCCESS,
        "next_agent": None,
    }
```

---

## 5. Module 5 — Independent State

Module 5 (GraphDB + YouTube) does not use PlatformState.  
It keeps doc_id / file_hash as common keys so that it can be connected to the KMS later.

```python
class Module5State(TypedDict, total=False):
    """Independent State only for Module 5."""
    # common keys (must be kept for a later KMS connection)
    doc_id:            str           # UUID v4 — must be created
    file_hash:         str           # SHA-256 — duplicate detection + KMS matching
    source_system:     str           # always "graph_youtube"
    original_filename: str

    # results
    entities:          list[dict]    # extracted entities
    relations:         list[dict]    # relations between entities
    keywords:          list[str]     # list of keywords
    recommend_query:   list[str]     # YouTube search queries
    youtube_results:   list[dict]    # YouTube recommendation results

    # state
    status:            str           # "stored | failed"
    error_message:     str
```

---

## 6. State Invariants

```
□ The 14 common fields of PlatformState must not be redefined in another TypedDict
□ Module 5 does not inherit PlatformState (independent State)
□ task_id is created by Module 1 and never changed after that
□ trace_id is created by Module 1 and never changed after that
□ analysis_results must not be overwritten — always append to the existing list (+= pattern)
□ status is updated only in the final return of each module
```
