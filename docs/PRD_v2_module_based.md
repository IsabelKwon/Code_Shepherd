# PRD v2.0 — Internal Knowledge Management + New Developer Onboarding Platform (Module-Based)

**Version**: v2.0 | **Based on**: Module 0~5 | **Previous version**: PRD v1.1 (based on Dev1~Dev5)  
**Date**: 2026-06-04 | **Status**: final

---

## 1. The Product in One Line

> A MAS-based platform where AI structures internal knowledge automatically and automates code review and learning paths for new developers.

**Two core goals:**

- **KMS (Knowledge Management System)**: internal documents → normalized to Markdown → structured storage → natural language search
- **Onboarding automation**: KMS knowledge → PR code review → personalized learning recommendations → growth tracking

---

## 2. System Architecture — Module Map

```
  New developer submits PR    Teammate asks a question    Teammate uploads a document
         │                          │                          │
         └──────────────────────────┘                          │
                                    │                          ▼
                                    ▼              ┌───────────────────────────────────┐
              ┌─────────────────────────────────── │  Module 0: KMS knowledge pipeline │
              │        Module 1: Orchestrator      │  upload → convert → check → save  │
              │  (LangGraph StateGraph, router)    │  PostgreSQL + pgVector + GraphDB  │
              └─────────────────────────────────── └───────────────────────────────────┘
                              │  when KMS search is needed ─▶  ▲
                              │  ◀────────────── returns chunk_id / context
                              │
                              │  PR review request
                              ▼
              ┌─────────────────────────────────────────────────┐
              │        asyncio.gather (runs in parallel)        │
              └─────────────────────────────────────────────────┘
                       │                              │
                       ▼                              ▼
         ┌──────────────────────┐       ┌──────────────────────┐
         │      Module 2:       │       │      Module 3:       │
         │  static + security   │       │  tests + performance │
         │     (uses KMS)       │       │     (uses KMS)       │
         └──────────────────────┘       └──────────────────────┘
                       └──────────────┬────────────────┘
                                      │
                                      ▼
              ┌─────────────────────────────────────────────────┐
              │            Module 4: Curriculum agent           │
              │   uses KMS · issue-based learning suggestions   │
              │     → GitHub PR comment + Slack + dashboard     │
              └─────────────────────────────────────────────────┘

  Separate document upload
         │
         ▼
  ┌────────────────────────────────────────────────────────────────┐
  │  Module 5: GraphDB + YouTube — independent (KMS can be added)  │
  │  separate web UI → Neo4j Aura → relation graph → YouTube recs  │
  └────────────────────────────────────────────────────────────────┘
```

---

## 3. Module Responsibilities

### Module 0. KMS Internal Knowledge Pipeline

**MAS pattern**: Sequential Pipeline (each Stage depends on the output of the previous Stage)

**Role**: the knowledge store of the whole service; converts internal documents into knowledge AI can search, and stores it.

**Processing flow:**
```
Document upload (PDF/DOCX/PPTX/TXT)
    → Stage 1: DocumentParser (Upstage/Gemini Multimodal)
    → Stage 2: MarkdownValidate (quality check + retry + HITL)
    → Stage 3: Chunking (deterministic split, 512 tokens/overlap 128)
    → Stage 4: ChunkValidate (rule-based check)
    → Stage 5: MetadataExtract (category/tags/entities)
    → Stage 6: StoreRoute (pgVector + PostgreSQL + GraphDB)
```

**Input:**
```json
{
  "file": "multipart/form-data",
  "source": "upload | notion | confluence | slack",
  "uploaded_by": "user_id"
}
```

**Output:**
```json
{
  "doc_id": "uuid",
  "status": "stored | hitl_pending | failed",
  "quality_score": 0.85,
  "chunk_count": 12,
  "trace_id": "trc_0001_{doc_id_8hex}"
}
```

**Uses KMS**: it is the KMS — the KMS source for the other modules  
**HITL conditions**: quality_score < 0.8, table/image structure lost, Parent-Child link failure

---

### Module 1. Orchestrator

**MAS pattern**: Supervisor (LangGraph StateGraph, conditional_edges)

**Role**: receive user/webhook requests → classify intent → route to modules → collect results → final response.

**Input:**
```json
{
  "request_type": "pr_review | kms_query | onboarding | architecture",
  "payload": {
    "pr_id": "github-pr-number",
    "pr_diff": "unified diff string",
    "user_id": "string"
  }
}
```

**Output:**
```json
{
  "task_id": "uuid",
  "verdict": "lgtm | rework | escalate",
  "comment_body": "GitHub comment in markdown format",
  "learning_resources": [{"title": "...", "url": "..."}],
  "escalation": {"required": false, "slack_channel": null}
}
```

**Uses KMS**: Yes — finds related context with pgVector cosine similarity search  
**GitHub Webhook**: HMAC-SHA256 signature verification required (403 without X-Hub-Signature-256)

---

### Module 2. Static Analysis + Security Analysis

**MAS pattern**: Parallel Independent Agent (asyncio.gather, 30-second timeout)

**Role**: analyze the PR diff → static analysis (ESLint/Pylint/cyclomatic complexity) + security detection (SQL Injection/XSS/CSRF/CVE).

**Input (filled by Module 1):**
```json
{
  "task_id": "uuid",
  "pr_diff": "string",
  "context": {
    "architecture_docs": ["chunk_id_1"],
    "coding_conventions": "string",
    "previous_pr_issues": ["N+1 query"]
  }
}
```

**Output (Output Contract — see section 6):**
```json
{
  "task_id": "uuid",
  "agent": "static_analysis | security_scan",
  "module_id": "module_2",
  "issues": [...],
  "summary": {"critical": 0, "major": 2, "minor": 5},
  "execution_ms": 1200
}
```

**Uses KMS**: Yes — looks up coding convention and security guide chunks  
**Timeout**: 30 seconds (replaced with an empty result if exceeded, fail recorded in agent_traces)

---

### Module 3. Test Verification + Performance Analysis

**MAS pattern**: Parallel Independent Agent (asyncio.gather, 30-second timeout)

**Role**: coverage measurement (Major if below 80%) + N+1 query detection + time complexity estimation.

**Input**: same structure as Module 2  
**Output**: same Output Contract as Module 2 (`agent: "test_verification | performance"`)  
**Uses KMS**: Yes — looks up test guide and performance optimization pattern chunks

---

### Module 4. Curriculum Agent

**MAS pattern**: Cyclical Feedback Loop (LangGraph cyclical graph + HITL)

**Role**: collect Module 2/3 issues → 3-way verdict → personalized feedback → GitHub comment + Slack notification → curriculum generation.

**3-way verdict logic:**
```
Critical >= 1  → escalate  (immediate Slack notification)
Major >= 3     → rework    (with hints, up to 3 retries)
Otherwise      → lgtm      (asks a senior for final approval)
```

**Input**: Module 1 State + list of Module 2/3 Output Contracts  
**Output (→ FE / GitHub / Slack):**
```json
{
  "task_id": "uuid",
  "verdict": "lgtm | rework | escalate",
  "comment_body": "markdown",
  "learning_resources": [...],
  "onboarding_update": {"issue_pattern": "N+1 query", "occurrence_count": 3}
}
```

**Uses KMS**: Yes — looks up learning material chunks + past PR history  
**No auto-merge**: a human always gives the final senior approval

---

### Module 5. Independent GraphDB + YouTube Recommendation Module

**MAS pattern**: independent Pipeline (currently separate from Modules 0~4)

**Role**: document upload in a separate web UI → entity/relation extraction → saved to Neo4j Aura → relation graph visualization → keyword-based YouTube recommendations.

**Independence**: no direct connection to Modules 0~4. Can be connected to the KMS later through doc_id / file_hash.

**Input:**
```json
{
  "file": "multipart/form-data",
  "source_system": "graph_youtube"
}
```

**Output:**
```json
{
  "doc_id": "uuid",
  "source_system": "graph_youtube",
  "entities": [...],
  "relations": [...],
  "keywords": [...],
  "youtube_recommendations": [{"title": "...", "url": "..."}]
}
```

**KMS extension point**: doc_id / file_hash → designed so that it can be matched with KMS chunk_id later. See section 9.

---

## 4. Common Output Contract (Required for Every Module)

Communication between modules follows this contract exactly. Fields can be added but not removed.

```json
{
  "task_id": "uuid",
  "trace_id": "string",
  "agent_name": "string",
  "module_id": "module_0 | module_1 | ... | module_5",
  "status": "success | fail | hitl_pending | escalated",
  "issues": [
    {
      "severity": "Critical | Major | Minor",
      "line": 42,
      "file": "src/auth.py",
      "message": "string",
      "rule_id": "string",
      "suggestion": "string"
    }
  ],
  "summary": {"critical": 0, "major": 2, "minor": 5},
  "validation_result": "pass | fail | skip",
  "execution_ms": 1200,
  "next_agent": "module_4 | null"
}
```

---

## 5. Clean Architecture Layers

```
[Frameworks & Drivers]   FastAPI, LangGraph, PostgreSQL, pgVector, Neo4j, GitHub API, Slack
        ↑ depends on
[Interface Adapters]     API contract JSON, Repository implementations, webhook handlers
        ↑ depends on
[Use Cases / Application] Agent logic of each module (Module 0~5)
        ↑ depends on
[Entities / Domain]      Document, Chunk, PRReview, MistakePattern, AgentTrace, GraphNode
```

**Dependency direction**: always points inward (to the domain). Upper layers reference lower layers only through interfaces.

---

## 6. LangSmith / Harness Criteria

**Every module runs through `AgentHarness` in `common/harness.py`.**

```python
# environment variables (must include your own GitHub ID)
LANGCHAIN_TRACING_V2=true
LANGCHAIN_PROJECT=module1-yourGitHubId  # module + GitHub ID
```

**Trace ID scheme:**
```
document pipeline:  trc_000{stage}_{doc_id_8hex}
PR review:          pr_{12-digit hex}
sub-trace:          {parent_trace_id}_{agent_name}_{4-digit hex}
```

---

## 7. DB Schema Essentials

| Store | Used for | Main tables/collections |
|--------|------|-------------------|
| PostgreSQL | Metadata, PR history, trace logs | users, documents, chunks, pr_reviews, agent_traces, categories |
| pgVector | Embedding vector search | chunk_embeddings (vector(1024), Ollama bge-m3) |
| Neo4j Aura | Entity-relation graph | Module 0 GraphDB + independent Module 5 graph |
| GCS/MinIO | Original file storage | PDF, DOCX, original images |

**Table names**: `developers` ❌ → `users` ✅ / `dev_id` ❌ → `user_id` ✅

---

## 8. Milestones (by Module)

| Week | Goal | Modules | Done when |
|------|------|-----------|-----------|
| Week 1 | DB schema + API contract + mock server | All | Contract documents finished, seed data INSERTed |
| Week 2~3 | P0 of each module (mock-based) | Modules 0~5, developed independently | Runs on its own + unit tests pass |
| Week 4 | 5 steps of the Module 0 document pipeline finished | Mainly Module 0 | Real document → stored in pgVector confirmed |
| Week 5 | Mock → real module connection (Module 1 calls Modules 2/3) | Modules 1~4 integration | PR submitted → comment confirmed E2E |
| Week 6 | P1 features + bug fixes + preparing to connect Module 5 | All | Full demo scenario works |

---

## 9. HITL Risk Prevention Rules

| Situation | Threshold | Handling |
|------|--------|------|
| Markdown quality score | < 0.8 | Add to the HITL queue, stop automatic progress |
| Table/image structure lost | When it happens | Add to the HITL queue |
| Critical security issue | >= 1 | Escalate to Slack immediately |
| Number of rework requests | > 3 | Ask a senior to step in directly |

> **No auto-merge.** A human always gives the final senior approval.
