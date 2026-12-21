# Team Development Guidelines

**Audience**: owners of every module (Module 0 ~ Module 5, FE)  
**Purpose**: entry point for collaboration — detailed rules are linked in the reference documents below.

> **Detailed Agent/Validation/Harness/Pydantic rules** → [`docs/GLOBAL_AGENT_RULE.md`](GLOBAL_AGENT_RULE.md)  
> **LangGraph state schema** → [`docs/AGENT_STATE_SCHEMA.md`](AGENT_STATE_SCHEMA.md)  
> **Output Contract between modules** → [`docs/MODULE_CONTRACT.md`](MODULE_CONTRACT.md)  
> **Branch structure in detail** → [`docs/branch-strategy.md`](branch-strategy.md)

---

## 1. Branch Strategy (Summary)

| Branch | Role |
|--------|------|
| `main` | Deployment branch — no direct push |
| `dev` | Integration branch — target of feature/* PRs |
| `feature/*` | Development branch for each module |

```text
feature/{module}  →  PR  →  dev  →  (Week 5 integration)  →  main
```

---

## 2. Development Process

### PR Requirements

```text
□ Unit tests pass (mock-based, no real DB/LLM)
□ Output Contract changed → update docs/MODULE_CONTRACT.md + notify affected modules
□ src/common/state.py changed → state it in the PR description + notify all modules
□ At least 1 code review approval
```

### Never Do

```text
✗ Push directly to main
✗ Change files owned by another module without agreement
✗ --force push / --no-verify
✗ Auto-merge code (a human always makes the final decision on a PR)
```

---

## 3. Shared Development Principles

- No direct imports between modules — communicate only through Output Contract JSON
- Stay callable by the Orchestrator (Module 1)
- Type hints are required on every function signature (TypedDict or Pydantic)
- SQL uses parameter binding only — never build SQL with f-strings

### Common Return Fields (Required)

```python
{
    "trace_id": "...",         # linked to the LangSmith trace
    "status": "success | failed | pending | hitl_required",
    "error_message": None      # None on success, a string on failure
}
```

> Full agent output contract → [`docs/GLOBAL_AGENT_RULE.md §4`](GLOBAL_AGENT_RULE.md)

---

## 4. Agent / Workflow / LLM Node / Tool

> **Already defined** → [`docs/GLOBAL_AGENT_RULE.md §1`](GLOBAL_AGENT_RULE.md)

---

## 5. LangSmith + Harness

> **Already defined** → [`docs/GLOBAL_AGENT_RULE.md §7~8`](GLOBAL_AGENT_RULE.md)  
> **Quick start** → [`docs/harness-guide.md`](harness-guide.md)

### LangSmith Project Naming (Summary)

```bash
# During development: always include your GitHub ID
LANGCHAIN_PROJECT=module{N}-{yourGitHubId}

# Integration week (Week 5)
LANGCHAIN_PROJECT=onboarding-platform-integrated
```

---

## 6. Switching Between Mock and Real LLM

```bash
USE_MOCK_LLM=true    # during development (no real API calls)
USE_MOCK_LLM=false   # integration tests / demo
```

Switch with the environment variable only, with no code changes.

## 7. Detailed Specs per Module

Before you start coding, check the current branch and read its spec document first.

| Branch | Documents to read |
|--------|--------------|
| `feature/module4-curriculum` | [`backend/m4/BACKEND_SPEC.md`](backend/m4/BACKEND_SPEC.md) (backend) [`frontend/src/pages/learning/FRONTEND_SPEC.md`](frontend/src/pages/learning/FRONTEND_SPEC.md) (frontend) |
