# MODULE_CONTRACT.md — Input/Output Contract per Module

**Version**: v1.0 | **Date**: 2026-06-04  
**This document is the only contract for communication between modules. Every affected module must be notified of changes.**

---

## How to Read the Contracts

In each module contract:
- **input**: State fields this module expects to receive
- **output**: State fields this module returns (added to/updating existing fields)
- **required_state_fields**: fields that must be filled before this module runs
- **uses_kms**: whether it calls the Module 0 pgVector search

---

## Module 0 — KMS Internal Knowledge Pipeline

```yaml
module_id:    module_0_kms
module_name:  KMS internal knowledge pipeline
responsibility: >
  Converts internal documents (PDF/DOCX/PPTX/TXT) to Markdown,
  chunks them, extracts metadata and stores them in pgVector/PostgreSQL/GraphDB.
  Produces the KMS search source for the other modules.

input:
  - file: multipart/form-data
  - source: "upload | notion | confluence | slack"
  - uploaded_by: str (user_id)

output:
  - doc_id: str (UUID)
  - status: "stored | hitl_pending | failed"
  - quality_score: float
  - chunk_count: int
  - trace_id: str (trc_000{stage}_{doc_id_8hex})

required_state_fields: []   # independent pipeline, does not use PlatformState

uses_kms: false             # it is the KMS source itself
uses_langsmith: true

validation_rule:
  - Stage 2: quality_score >= 0.8 (HITL if below)
  - Stage 4: chunk length 100~1500 tokens (HITL if exceeded)
  - Stage 5b: checks that required metadata fields exist

retry_rule:
  - Stage 2: max 2 times (STAGE2_MAX_FIX_ATTEMPTS env)
  - Stage 1: 1 Gemini Multimodal fallback if Upstage fails
  - Other stages: no retry → HITL

error_rule:
  - quality_score < 0.8: add to the HITL queue
  - Table/image structure lost: add to the HITL queue
  - Parent-Child link failure: add to the HITL queue
  - DB save failure: status=failed, recorded in agent_traces
```

**Trace ID per stage:**
```
Stage 1: trc_0001_{doc_id_8hex}
Stage 2: trc_0002_{doc_id_8hex}
Stage 3: trc_0003_{doc_id_8hex}
Stage 4: trc_0004_{doc_id_8hex}
Stage 5: trc_0005_{doc_id_8hex}
Stage 6: trc_0006_{doc_id_8hex}
```

---

## Module 1 — Orchestrator

```yaml
module_id:    module_1_orchestrator
module_name:  Orchestrator
responsibility: >
  Receives GitHub webhooks, classifies the request type,
  calls Modules 2/3 in parallel, collects the results and passes them to Module 4.
  Also handles KMS context search (pgVector).

input:
  # GitHub webhook payload
  - X-Hub-Signature-256: str (HMAC-SHA256 signature, 403 if missing)
  - payload:
      action: str
      pull_request:
        number: int
        diff_url: str
        user.login: str
      repository.full_name: str

output:  # initializes PlatformState
  - task_id: str (UUID, newly created)
  - trace_id: str (pr_{12-digit hex}, newly created)
  - request_type: RequestType
  - module_id: "module_1"
  - developer: DeveloperInfo (read from the users table)
  - pr_context: PRContext
  - kms_context: KMSContext (pgVector search results)
  - analysis_results: []  # initial value: empty list
  - issues: []
  - retry_count: 0
  - status: "running"

required_state_fields: []  # first entry point, responsible for initializing the State

uses_kms: true             # pgVector cosine similarity search
uses_langsmith: true

validation_rule:
  - Verify the GitHub webhook HMAC-SHA256 signature (X-Hub-Signature-256)
  - Whether user_id exists in the users table (defaults to skill_level="junior" if not)
  - Check that the request_type classification result is valid

retry_rule:
  - 0 KMS search results: return an empty list and continue without an error
  - GitHub API 429: wait 60 seconds, then retry once
  - Intent classification failure: continue with the default "pr_review"

error_rule:
  - No X-Hub-Signature-256: return 403 immediately
  - GitHub API 401/403: Slack escalation + status=fail
  - No user_id: default skill_level="junior", warning log
```

**Routing logic:**
```python
def route(state: PlatformState) -> str:
    if state["request_type"] == RequestType.PR_REVIEW:
        return "parallel_analysis"    # runs Modules 2 + 3 at the same time
    elif state["request_type"] == RequestType.KMS_QUERY:
        return "kms_chat"             # Module 0 Chat API
    return "end"
```

---

## Module 2 — Static Analysis + Security Analysis

```yaml
module_id:    module_2_static_security
module_name:  Static analysis + security analysis
responsibility: >
  Runs static analysis on the PR diff (ESLint/Pylint/cyclomatic complexity)
  and detects security vulnerabilities (SQL Injection/XSS/CSRF/CVE).
  Module 1 runs it in parallel with Module 3 through asyncio.gather.

input:  # read from PlatformState
  - task_id: str
  - trace_id: str
  - pr_context.pr_diff: str       (what is analyzed)
  - kms_context: KMSContext        (coding conventions, reference to past issues)
  - developer.skill_level: str     (adjusts the level of feedback)

output:  # added to PlatformState
  - analysis_results: [AgentResult]   (appended to the existing list)
  - issues: [IssueItem]               (appended to the existing list)
  - module_id: "module_2"
  - status: AgentStatus

# Output Contract (AgentResult format)
agent_result:
  task_id: str
  trace_id: str
  agent_name: "StaticAnalysisAgent | SecurityScanAgent"
  module_id: "module_2"
  status: "success | fail | hitl_pending"
  issues:
    - severity: "Critical | Major | Minor"
      line: int
      file: str
      message: str
      rule_id: str     # e.g. "SEC-001", "PERF-001", "STYLE-001"
      suggestion: str
  summary:
    critical: int
    major: int
    minor: int
  validation_result: "pass | fail | skip"
  execution_ms: int
  next_agent: null

required_state_fields:
  - task_id
  - trace_id
  - pr_context

uses_kms: true      # looks up security guide and coding convention chunks in the KMS
uses_langsmith: true

validation_rule:
  - Step 1: AgentResult Pydantic validation
  - Step 2: execution_ms > 0, type check of the issues list
  - Step 3: rule_id format check (e.g. "SEC-001")

retry_rule:
  - Timeout (30 seconds): return make_timeout_result(), agent_traces status=fail
  - LLM JSON parsing failure: after 1 retry, {"issues": [], "error": "parse_failed"}
  - Others: no retry

error_rule:
  - Timeout: return an empty AgentResult (the pipeline does not stop)
  - Analysis failure: record status=fail + error_message, pass an empty result to Module 4
```

**Sub-trace ID pattern:**
```
pr_{12-digit hex}_static_analysis_{4-digit hex}
pr_{12-digit hex}_security_scan_{4-digit hex}
```

---

## Module 3 — Test Verification + Performance Analysis

```yaml
module_id:    module_3_test_performance
module_name:  Test verification + performance analysis
responsibility: >
  Analyzes test coverage (Major if below 80%) and
  detects N+1 query and time complexity issues.
  Runs in parallel with Module 2 through asyncio.gather.

input:  # same structure as Module 2
  - task_id: str
  - trace_id: str
  - pr_context.pr_diff: str
  - kms_context: KMSContext
  - developer.skill_level: str

output:  # same pattern as Module 2
  - analysis_results: [AgentResult]   (appended to the existing list)
  - issues: [IssueItem]               (appended to the existing list)
  - module_id: "module_3"
  - status: AgentStatus

# Output Contract (AgentResult format)
agent_result:
  agent_name: "TestVerificationAgent | PerformanceAgent"
  module_id: "module_3"
  # the other fields have the same structure as Module 2

required_state_fields:
  - task_id
  - trace_id
  - pr_context

uses_kms: true       # looks up test guide and performance pattern chunks in the KMS
uses_langsmith: true

validation_rule:
  - Step 1: AgentResult Pydantic validation
  - Step 2: check that the coverage value is within 0~100
  - Step 3: whether there is a line number as evidence for N+1 detection

retry_rule:  # same as Module 2
  - Timeout (30 seconds): return make_timeout_result()
  - LLM JSON parsing failure: retry once

error_rule:  # same as Module 2
  - Timeout: return an empty AgentResult
  - Analysis failure: record status=fail + error_message
```

---

## Module 4 — Curriculum Agent

```yaml
module_id:    module_4_curriculum
module_name:  Curriculum agent (Evaluator + Feedback Loop)
responsibility: >
  Collects the Module 2/3 results, gives a 3-way verdict (lgtm/rework/escalate),
  writes GitHub comments, escalates to Slack and generates a curriculum.
  Detects repeated mistake patterns, records them in pr_reviews and recommends learning material.

input:  # read from PlatformState
  - task_id: str
  - trace_id: str
  - analysis_results: List[AgentResult]   (list of Module 2/3 results)
  - issues: List[IssueItem]               (list of all issues)
  - developer: DeveloperInfo              (personalizes learning recommendations)
  - kms_context: KMSContext               (reference to issues in past PRs)

output:
  - verdict: "lgtm | rework | escalate"
  - comment_body: str                     (GitHub comment in markdown)
  - learning_resources: List[dict]        (list of learning material)
  - onboarding_update: dict               (data for updating pr_reviews)
  - escalation:
      required: bool
      slack_channel: str | null
      message: str | null
  - module_id: "module_4"
  - status: AgentStatus
  - next_agent: null

# Verdict logic (fixed rules, the LLM must not change them)
verdict_rule:
  - analysis_results.summary.critical >= 1  →  escalate
  - analysis_results.summary.major >= 3     →  rework
  - Otherwise                                →  lgtm

required_state_fields:
  - task_id
  - trace_id
  - analysis_results
  - developer

uses_kms: true       # looks up learning material chunks, searches issue patterns in past PRs
uses_langsmith: true

validation_rule:
  - Step 1: check that verdict is one of "lgtm | rework | escalate"
  - Step 2: if Critical >= 1 but verdict != "escalate", force the correction
  - Step 3: minimal check of the comment_body markdown format (no empty string)

retry_rule:
  - LLM comment generation failure: use the default template instead (no retry)
  - Slack notification failure: only log and continue
  - GitHub comment 429: wait 60 seconds, then retry once

error_rule:
  - GitHub API 401/403: Slack escalation + status=fail
  - Slack notification failure: warning log only, the pipeline does not stop
  - pr_reviews INSERT failure: warning log, continue (non-essential record)

# Auto-merge is strictly prohibited
auto_merge: false    # a human always gives the final senior approval
```

**→ Frontend / GitHub / Slack output format:**
```json
{
  "task_id": "uuid",
  "pr_id": "42",
  "verdict": "lgtm | rework | escalate",
  "comment_body": "## Code Review Result\n...",
  "learning_resources": [
    { "title": "Guide to preventing N+1 queries", "url": "notion://..." }
  ],
  "escalation": {
    "required": true,
    "slack_channel": "#team-security",
    "message": "Critical: SQL injection found — PR #42"
  },
  "onboarding_update": {
    "issue_pattern": "N+1 query",
    "occurrence_count": 3
  }
}
```

---

## Module 5 — Independent GraphDB + YouTube Recommendation

```yaml
module_id:    module_5_graph_youtube
module_name:  Independent GraphDB + YouTube recommendation
responsibility: >
  Takes documents uploaded in a separate web UI, extracts entities/relations
  and stores them in Neo4j Aura. Recommends YouTube videos based on keywords.
  It currently runs independently of Modules 0~4, but keeps doc_id/file_hash
  as common keys so that it can be connected to the KMS later.

input:
  - file: multipart/form-data
  - source_system: "graph_youtube"  (fixed value)

output:  # Module5State format (independent of PlatformState)
  - doc_id: str (UUID, must be created)
  - file_hash: str (SHA-256)
  - source_system: "graph_youtube"
  - original_filename: str
  - entities: List[dict]
  - relations: List[dict]
  - keywords: List[str]
  - recommend_query: List[str]
  - youtube_results: List[dict]
  - status: "stored | failed"

required_state_fields: []  # independent pipeline

uses_kms: false            # no KMS connection in the MVP
                           # later: can be matched with the KMS by doc_id/file_hash
uses_langsmith: true

validation_rule:
  - Step 1: whether doc_id, source_system, original_filename exist
  - Step 2: check that the entities list is not empty
  - Step 3: check that the youtube_results URL format is valid

retry_rule:
  - Entity extraction failure: return an empty list after 1 retry
  - Neo4j save failure: status=failed after 1 retry
  - YouTube API failure: return an empty list, the pipeline does not stop

error_rule:
  - Neo4j connection failure: status=failed, error_message recorded
  - YouTube API 429: return an empty list (no notification)
  - File parsing failure: return status=failed immediately

kms_extension_points:
  - doc_id: can be matched later with doc_id in the KMS documents table
  - file_hash: basis for detecting duplicates of the same KMS document + linking
  - To be added later: chunk_id, embedding, pgVector connection
```

---

## Module 6 — External Document Knowledge Graph (M6, HTTP API)

```yaml
module_id:    module_6_knowledge_graph
module_name:  External document knowledge graph pipeline (FastAPI + Celery + Neo4j)
responsibility: >
  Takes the URL of an external document, runs the 5-step pipeline
  Prescan→Crawl→Extract→HITL→WriteGraph asynchronously, and builds
  a Concept graph in Neo4j after HITL approval. It is a separate FastAPI service,
  independent of PlatformState; the frontend reaches it through the Vite proxy `/m6-api` → `m6:8007`.

# This is an independent HTTP service, not based on PlatformState, so
# input/output are defined as HTTP request/response formats instead of PlatformState fields.
endpoints:
  - POST /documents/check-duplicate
      request:  { url: HttpUrl }
      response: { is_duplicate: bool, doc_id: str | null }

  - POST /documents/metadata/learn
      request:  { framework: str, pattern: str, supported_langs: [str], default_lang: str | null }
      response: { framework: str, status: "learned" }

  - POST /pipeline/trigger          (202)
      request:  { doc_id: HttpUrl }   # URL of the original document
      response: { session_id: str, message: str }
      side_effect: starts a Celery chain (prescan|crawl|extract) asynchronously

  - GET /pipeline/stream/{session_id}   (SSE, text/event-stream)
      events: connected | log | step_update | heartbeat | finished
      channel: Redis pub/sub "pipeline:{session_id}"

  - GET /staging/{session_id}
      response: { items: [StagingConcept] }
      # StagingConcept = GraphNode + { staging_id, state }
      # GraphNode = { id, name, status, domains, infer_action?, infer_confidence?,
      #               target_concept_name?, cwe_id?, owasp_id?, severity?,
      #               description_ko?, aliases?, mechanisms? }
      # status: infer_action in (MERGE, RELATED_TO) → "MERGE_PENDING", else "DRAFT"

  - GET /staging/{session_id}/diff
      response: { draft: int, approved: int, committed: int }   # DiffSummary

  - POST /staging/{id}/approve      (200)
      # id exists as staging_concepts.id → single approval (FOR UPDATE SKIP LOCKED)
      single_response: { id: str, state: "APPROVED" }   # 409 in progress, 400 not DRAFT
      # if id does not exist, it is treated as session_id → bulk approval of the session
      bulk_response:   { session_id: str, approved: int }

  - POST /staging/{id}/reject       (200)
      single_response: { id: str, state: "REJECTED" }   # 400 not DRAFT
      bulk_response:   { session_id: str, rejected: int }

  - POST /staging/{session_id}/commit   (202)
      response: { session_id: str, status: "write_graph_triggered" }
      side_effect: write_graph_task.apply_async(args=[session_id])

  - GET /graph/topology
      response: { nodes: [GraphNode (status="COMMITTED")], edges: [{source, target, type}] }
      source: Neo4jConceptRepo.get_topology() — Concept nodes + RELATED_TO edges

required_state_fields: []   # independent service, does not use PlatformState
uses_kms: false
uses_langsmith: true        # LANGCHAIN_PROJECT=module6-{githubId}

validation_rule:
  - All SQL uses asyncpg parameter binding ($1, $2 ...) — no f-string SQL
  - Staging approval uses SELECT FOR UPDATE SKIP LOCKED to prevent double approval
  - Moving to state=APPROVED while all 3-Factor scores
    (score_jaro_winkler/name_vector/desc_vector) are 0.0 is not allowed (see ★ in schema.sql)

error_rule:
  - approve 409: staging item already being processed or does not exist
  - approve/reject 400: item is not in the DRAFT state
```

---

## Summary of the Flow Between Modules

```
GitHub Webhook
    │
    ▼
Module 1 (Orchestrator)
    ├── pgVector search (uses the Module 0 KMS)
    │
    ├── asyncio.gather([
    │       Module 2 (static analysis + security),
    │       Module 3 (tests + performance)
    │   ])
    │       each module adds an AgentResult to analysis_results
    │
    └── Module 4 (curriculum)
            ├── collects analysis_results → 3-way verdict
            ├── writes the GitHub comment
            ├── Slack escalation (if Critical)
            └── pr_reviews + learning recommendations

Module 5 (independent)
    ← runs on its own from a separate web UI
    → saves to Neo4j Aura
    → YouTube recommendations
    → keeps doc_id / file_hash (ready for a later KMS connection)
```

---

## How to Change a Contract

1. Edit the contract of that module in this document.
2. State "CONTRACT CHANGE: module_{N} output changed" in the PR description.
3. Notify the owners of the affected modules directly.
4. Update the tests of the affected modules together.
5. Sync CLAUDE.md section 5 (Output Contracts) as well.
