# CodeSheppard — Backend Specification
# Phase 1: MVP (single RAGAS loop) → Phase 2: Multi-Agent (3-agent pipeline)
# This file contains every specification needed for the backend implementation.

---

## Prerequisites — Read Before You Start

> **Working path restriction**
> Create or modify backend files only inside the path below.
>
> ```
> backend/m4/
> ```
>
> Never modify files outside this path
> (api-core, _shared, m0~m3, m5, etc.).
> Importing and reading shared modules (_shared, api-core) is allowed.
> If a shared module needs to change, check with the user first.

---

## 0. AI Model Settings (Gemini API)

| Role | Model | Used for |
|------|------|------|
| Fast, low-cost LLM | `gemini-2.5-flash` | Curator Agent, Builder Agent, card generation |
| High-performance LLM | `gemini-2.5-pro` | Validator Agent (RAGAS evaluation) |
| Embedding | `bge-m3` (local Ollama) — Phase 1 | embed_query() — **confirmed**: `EMBEDDING_PROVIDER=ollama`, `OLLAMA_EMBEDDING_MODEL=bge-m3`, **1024 dimensions** (checked against the real Cloud SQL `chunk_embeddings.embedding` column, set in `.env`). **Must be the same model** as the KMS document embeddings (coding agent output is vectorized with embed_query() → similarity search on chunk_embeddings). **When moving to Google Cloud**: planned change to `text-multilingual-embedding-002` (768 dimensions) → requires rebuilding `chunk_embeddings` + setting `PGVECTOR_DIMENSION=768` |

SDK: `google-generativeai` (Python)

---

## 1. Key Decisions — Phase 1 (MVP)

| Decision | Details |
|-----|-----|
| D1 | Remove LangGraph → simple function pipeline (learn_pipeline.py) |
| D2 | Async pipeline + status polling (POST /api/learn → 202) |
| D3 | user_id = extracted from the **JWT Bearer token** (`shared.auth.get_current_user` dependency). `pull_requests.user_id` (UUID) references `users.user_id` (docs/ddl.md §11). ~~not teams.team_id~~ **ASSUMPTION**: the mapping from the JWT `sub` claim → `pull_requests.user_id` needs to be confirmed (how cs_users.id → users.user_id are linked) |
| D4 | curriculum_plan UNIQUE(issue_id) + ON CONFLICT |
| D5 | Add llm_fallback BOOLEAN + status TEXT to curriculum_plan |
| D6 | Add error_message TEXT to curriculum_plan |
| D7 | 4 pytest unit tests first (E2E in Phase 2) |
| D8 | FastAPI BackgroundTasks (Celery in Phase 2) |
| D9 | `chunk_embeddings` HNSW index — already exists on the existing table (docs/ddl.md §5). Nothing to add |
| D10 | Trigger = web page popup modal. No scan_id; the server finds the latest PR automatically |
| D11 | Automatic POST /api/complete when the card page loads (no separate complete button) |
| D12 | No need to store github_comment_id |
| D13 | pull_requests columns: id(UUID), user_id(UUID) — **references users.user_id** (not teams.team_id, corrected), week_id, github_pr_url, github_pr_number, status, coverage, is_lgtm, submitted_at, repository_full_name. Actual model: `backend/api-core/app/models/pull_request.py` |
| D14 | Design a reason field into the ragas_eval() return value — None in Phase 1, used for strategy branching in Phase 2 |
| D15 | If RAG returns fewer than 2 results, remove domain and retry once (rule-based). Replaced by the Curator in Phase 2 |
| D16 | Card type branching (concept explanation / code fix) is a conditional in Phase 1. Replaced by Curator output in Phase 2 |
| D17 | The architecture document is split into Phase 1 / Phase 2 sections in this file |
| D18 | Card depth personalization — Phase 1: DEEP if severity in [critical, high] OR mistake_count >= 3, otherwise QUICK. mistake_count = count in the review_issue table by user_id + keyword (see Section 8). Phase 2: decided dynamically by the Curator |
| D19 | The server finds the latest pull_request by user_id → automatically selects the top 3 review_issues by severity → generates 3 cards |
| D20 | Popup UX — "Learn" → "Would you like to start learning?" → click Yes → POST /api/learn |
| D21 | KMS internal documents are embedded offline in advance → stored in `chunk_embeddings` (no doc_chunk). Direct embedding with `scripts/embed_kms_docs.py` is done (2026-06-06). No changes after that |
| D34 | No mock data — review_issue rows are INSERTed directly into Cloud SQL (PostgreSQL) and read from the real DB. The USE_MOCK_LLM flag is not used |
| D35 | Real Gemini API calls — `GEMINI_API_KEY` is required in .env. Card generation (gemini-2.5-flash) + RAGAS judge (gemini-2.5-pro) |
| D36 | Agent run results, validation results and evaluation logs are all stored in Cloud SQL (PostgreSQL). See the table list in Section 20 |
| D28 | Coding agent input schema — github_id, scan_id, agent, severity, keyword, sub_category, code_context, code_snippet, suggestion, programming_language, framework, framework_version, name_of_function, reviewed_date |
| D29 | Split RAG search in 2 — search 1 (concept): keyword+sub_category+code_context+framework+version / search 2 (code example): keyword+sub_category+code_snippet |
| D30 | If both search 1 and search 2 return nothing, fall back to LLM generation (llm_fallback=True) |
| D31 | reviewed_date = the date the coding agent found the issue. Different from pull_requests.submitted_at |
| D32 | code_context = a description of what the code does. Used both in the search 1 query and on the card |
| D33 | rag_search() is implemented behind the abstract SearchAdapter interface. Phase 1: PgvectorAdapter. Can be replaced by FTSAdapter/HybridAdapter after the TODO-4 results |

---

## 2. Key Decisions — Phase 2 (Multi-Agent)

| Decision | Details |
|-----|-----|
| D22 | Curator Agent (gemini-2.5-flash) — developer profile + issue → {depth, focus, analogy, key_points, card_type, query_fields} |
| D23 | Builder Agent (gemini-2.5-flash) — generates the card from curator_instruction. Adds a parameter to the build_card() signature (backward compatible) |
| D24 | Validator Agent (gemini-2.5-pro + RAGAS) — returns with the reason field filled in |
| D25 | Communication between agents — function pipeline (message passing). No shared state |
| D26 | Phase 2 retry strategy — the Curator gives new instructions based on reason, then RAG searches again |
| D27 | Curator cost — 1 extra gemini-2.5-flash call ≈ $0.0001 per card. ~$0.0003 extra for 3 cards |
| D37 | Dynamic routing of RAG search categories — if query_fields["보안"] (security) equals the D15 fallback (build_search1_text), meaning Gemini judged the issue "unrelated to security" and left it empty, docs_concept (concept explanation) is searched in "코드성능검증" (code performance). If query_fields["코드성능검증"] is an empty string (no fallback; Gemini judged it "unrelated to performance"), docs_recommend (recommended learning) is searched in "보안". A general branch based on query_fields values, not hardcoded per issue type. The adapter.search() call order (concept→example→recommend) is kept |
| D38 | Changed the top 3 sort order — ORDER BY in `_find_top3_issues`/`_load_issues_with_plans` changed from `(severity_rank, created_at)` to `(created_at DESC, severity_rank)`. If the same PR is rescanned and review_issue rows are inserted several times, more recently inserted issues come first even when their severity is lower. severity_rank (D19) is only a tiebreaker between rows with the same created_at |

---

## 3. DB Schema Changes

```sql
-- [New table] curriculum_plan: not in the current DDL → must be created with an m4 Alembic migration
-- Separate from the existing curriculums/curriculum_weeks tables (docs/ddl.md §8,9):
--   curriculums: header of the whole curriculum (output of the M4 /curriculum endpoint)
--   curriculum_plan: one learning card per PR issue (for the card generation pipeline in this spec)
--
-- Phase 1: add columns to curriculum_plan
ALTER TABLE curriculum_plan ADD COLUMN status TEXT DEFAULT 'pending';
  -- 'pending' | 'running' | 'completed' | 'failed'
ALTER TABLE curriculum_plan ADD COLUMN llm_fallback BOOLEAN DEFAULT FALSE;
ALTER TABLE curriculum_plan ADD COLUMN error_message TEXT;
ALTER TABLE curriculum_plan ADD CONSTRAINT curriculum_plan_issue_id_unique UNIQUE (issue_id);

-- [Correction] no doc_chunk table → use the existing chunk_embeddings table (docs/ddl.md §5)
-- chunk_embeddings already has an HNSW index:
--   CREATE INDEX idx_chunk_embeddings_hnsw ON chunk_embeddings USING hnsw (embedding vector_cosine_ops);
-- The category filter uses the chunk_embeddings.metadata JSONB field:
--   metadata @> '{"category": "보안"}'
--   or metadata->>'category' = '보안'
-- category values (separate from the existing documents.category; finalized in T11 after checking the real data distribution):
--   '보안'        : official security/domain documents → used by search 1 (9 chunks)
--   '코딩컨벤션'  : internal coding conventions        → used by search 2 (55 chunks)
--   '코드성능검증': advanced learning material          → used by search 3 (1 chunk, placeholder — the D15 fallback always fires)

-- Phase 2: store the Curator result in curriculum_plan
ALTER TABLE curriculum_plan ADD COLUMN curator_instruction JSONB;
  -- {"depth": "deep", "focus": "...", "analogy": "...", "key_points": [...], "card_type": "concept"}
ALTER TABLE curriculum_plan ADD COLUMN ragas_reason TEXT;
  -- "low_faithfulness" | "low_relevancy" | null
ALTER TABLE curriculum_plan ADD COLUMN attempt_count INTEGER DEFAULT 0;

-- [New table] review_issue: stores the full coding agent input (D28, D31)
-- Not in the current DDL → must be created with an m4 Alembic migration
-- Separate from the existing scan_issues table (docs/ddl.md §13): scan_issues holds m2/m3 scan results,
-- review_issue holds the detailed coding agent input (code_snippet, framework, etc.)
-- NOTE: severity values differ from scan_issues (Critical/Major/Minor): critical/high/medium/low
--       → ASSUMPTION: the coding agent fills this table directly, separately from m2/m3
ALTER TABLE review_issue ADD COLUMN agent TEXT;
ALTER TABLE review_issue ADD COLUMN code_context TEXT;
ALTER TABLE review_issue ADD COLUMN code_snippet TEXT;
ALTER TABLE review_issue ADD COLUMN suggestion TEXT;
ALTER TABLE review_issue ADD COLUMN programming_language TEXT;
ALTER TABLE review_issue ADD COLUMN framework TEXT;
ALTER TABLE review_issue ADD COLUMN framework_version TEXT;
ALTER TABLE review_issue ADD COLUMN name_of_function TEXT;
ALTER TABLE review_issue ADD COLUMN reviewed_date TIMESTAMPTZ;
```

**Key points of the DB structure**
- `pull_requests.id` (UUID) = `scan_id`
- `pull_requests.user_id` (UUID) = `users.user_id` (docs/ddl.md §11). **Not teams.team_id** (corrected)
- Authentication: `Authorization: Bearer <JWT>` header → `shared.auth.get_current_user` → JWT `sub` claim
- **ASSUMPTION**: the JWT `sub` → `pull_requests.user_id` mapping needs to be confirmed (see the api-core auth flow)
- `curriculum_plan`, `review_issue` tables: not in the current DDL → a new m4 Alembic migration is needed

---

## 4. Coding Agent Input Schema (POST /api/ingest)

```json
{
  "github_id": "string",
  "scan_id": "uuid",
  "agent": "string",
  "severity": "critical|high|medium|low",
  "keyword": "string",
  "sub_category": "string",
  "code_context": "string",
  "code_snippet": "string",
  "suggestion": "string",
  "programming_language": "string",
  "framework": "string",
  "framework_version": "string",
  "name_of_function": "string",
  "reviewed_date": "ISO8601"
}
```

---

## 5. Design of the 3 RAG Searches (D29, D30, D33)

### How embed_query() Works

Combine review_issue column data in `column_name: value` format, then embed it with bge-m3.
(bge-m3 understands the meaning of each field better than with plain space concatenation)

```python
# app/kms/search_adapter.py

def build_search1_text(issue) -> str:
    # Search 1: keyword + sub_category + code_context
    parts = []
    if issue.keyword:       parts.append(f"keyword: {issue.keyword}")
    if issue.sub_category:  parts.append(f"sub_category: {issue.sub_category}")
    if issue.code_context:  parts.append(f"code_context: {issue.code_context}")
    return " ".join(parts)
# → "keyword: SQL Injection sub_category: input validation code_context: product search — user input inserted directly into the query"

def build_search2_text(issue) -> str:
    # Search 2: keyword + sub_category + code_snippet (if any) + programming_language + framework + framework_version
    parts = []
    if issue.keyword:              parts.append(f"keyword: {issue.keyword}")
    if issue.sub_category:         parts.append(f"sub_category: {issue.sub_category}")
    if issue.code_snippet:         parts.append(f"code_snippet: {issue.code_snippet[:300]}")
    if issue.programming_language: parts.append(f"language: {issue.programming_language}")
    if issue.framework:            parts.append(f"framework: {issue.framework}")
    if issue.framework_version:    parts.append(f"version: {issue.framework_version}")
    return " ".join(parts)
# → "keyword: SQL Injection sub_category: input validation code_snippet: def search(kw): ... language: Python framework: FastAPI version: 0.104.0"

def build_search3_text(issue) -> str:
    # Search 3: keyword + sub_category + programming_language + framework + version + code_snippet (if any)
    parts = []
    if issue.keyword:              parts.append(f"keyword: {issue.keyword}")
    if issue.sub_category:         parts.append(f"sub_category: {issue.sub_category}")
    if issue.programming_language: parts.append(f"language: {issue.programming_language}")
    if issue.framework:            parts.append(f"framework: {issue.framework}")
    if issue.framework_version:    parts.append(f"version: {issue.framework_version}")
    if issue.code_snippet:         parts.append(f"code_snippet: {issue.code_snippet[:300]}")
    return " ".join(parts)
# → "keyword: SQL Injection sub_category: input validation language: Python framework: FastAPI version: 0.104.0 code_snippet: def search(kw): ..."

async def embed_query(query_text: str) -> list[float]:
    # bge-m3 (Ollama) → 1024-dimension vector. Must be the same model as the KMS document embeddings
    response = await httpx.AsyncClient().post(
        f"{OLLAMA_BASE_URL}/api/embeddings",
        json={"model": OLLAMA_EMBEDDING_MODEL, "prompt": query_text}
    )
    return response.json()["embedding"]
```

```python
# SearchAdapter interface (D33) — Phase 1 uses PgvectorAdapter
# Can be replaced by FTSAdapter / HybridAdapter after the TODO-4 results (no change to pipeline code)

# Search 1 — concept explanation documents (category='보안')
# category filter: chunk_embeddings.metadata @> '{"category": "<value>"}' (JSONB query)
docs_concept = rag_search(await embed_query(build_search1_text(issue)),
    category='보안')
if len(docs_concept) == 0:
    docs_concept = None  # → fall back to LLM generation

# Search 2 — code example documents (category='코딩컨벤션')
# Without a code_snippet: use a metadata-based query instead (before_code = null)
if issue.code_snippet:
    docs_example = rag_search(embed_query(
        keyword, sub_category, code_snippet
    ), category='코딩컨벤션')
else:
    # no code_snippet → search with metadata such as name_of_function
    docs_example = rag_search(embed_query(
        keyword, sub_category, code_context,
        programming_language, framework, framework_version
    ), category='코딩컨벤션')
if len(docs_example) == 0:
    docs_example = None  # → fall back to LLM generation

# Search 3 — recommended learning documents (category='코드성능검증')
docs_recommend = rag_search(embed_query(
    keyword, sub_category, code_context,
    suggestion, programming_language,
    framework, framework_version
), category='코드성능검증')  # → chunk_embeddings.metadata->>'category' = '코드성능검증'
if len(docs_recommend) == 0:
    docs_recommend = None  # → fall back to LLM recommendations (the section is still shown)

card = build_card(
    issue=issue,
    docs_concept=docs_concept,
    docs_example=docs_example,
    docs_recommend=docs_recommend,
    depth=depth
)
# before_code: null if there is no code_snippet (the frontend renders a single column)
card["before_code"] = issue.code_snippet or None
llm_fallback = (docs_concept is None or docs_example is None)
# If llm_fallback=True, RAGAS evaluation is skipped → see Section 6
```

| | Search 1 | Search 2 | Search 3 |
|--|--------|--------|--------|
| Embedding input | keyword + sub_category + code_context | keyword + sub_category + code_snippet (if any) + programming_language + framework + version | keyword + sub_category + programming_language + framework + version + code_snippet (if any) |
| Document category | `보안` (chunk_embeddings.metadata->>'category') | `코딩컨벤션` | `코드성능검증` |
| Looks for | The concept: "why is this pattern bad?" | How to write correct code that follows the conventions | Material on code performance verification |
| Used on the card | Explanation section + why it is dangerous + why it matters | Basis for generating the After code | Recommended learning section |
| Before code | — | code_snippet input as-is (no RAG/LLM) | — |
| After code | — | RAG → LLM fix based on the conventions | — |
| fallback | LLM generation | LLM generation | General LLM recommendations (section kept) |

**chunk_embeddings.metadata categories** (no doc_chunk → chunk_embeddings is used)
- `보안` (security) — official security/domain documents → search 1
- `코딩컨벤션` (coding conventions) — internal coding conventions → search 2
- `코드성능검증` (code performance) — material/guides on code performance verification → search 3
- Phase 1: inserted directly with `scripts/embed_kms_docs.py` (see Section 19-3)

---

## 6. Phase 1: RAGAS Evaluation Loop

**Implementation**: RAGAS Python library + Gemini judge
```
pip install ragas
judge LLM: gemini-2.5-pro (see Section 0)
metrics: faithfulness, answer_relevancy
input format: question(keyword), contexts(list of docs chunks), answer(card body)
```

```python
from ragas.metrics import faithfulness, answer_relevancy
from ragas.llms import LangchainLLMWrapper
# Set Gemini as the RAGAS judge LLM (add ragas to requirements.txt)

def ragas_eval(card: dict, docs: list[str]) -> dict:
    # question = keyword (what was asked)
    # contexts = docs (3 search results combined: docs_concept + docs_example + docs_recommend)
    # answer = card["explanation"] + card["core_summary"]
    score = evaluate_with_ragas(question, contexts, answer)
    passed = (score["faithfulness"] >= 0.7 and score["answer_relevancy"] >= 0.7)
    return {"passed": passed, "reason": None}  # reason is filled in Phase 2 (D14)

# If llm_fallback=True, skip RAGAS — without docs there is nothing to measure faithfulness against
if not llm_fallback:
    # combine the 3 docs and pass them as RAGAS contexts
    all_docs = [*(docs_concept or []), *(docs_example or []), *(docs_recommend or [])]
    for attempt in range(3):
        card = build_card(query, depth=depth)
        result = ragas_eval(card, all_docs)
        if result["passed"]:
            break
        # Phase 1: retry with the same strategy (reason=None, so the strategy does not change)
        # Phase 2: new Curator instructions based on result["reason"]
    else:
        # 3 failures → fallback_card(), llm_fallback=True
        card = fallback_card(query)
        llm_fallback = True
```

**Thresholds**: faithfulness ≥ 0.7, answer_relevancy ≥ 0.7

> **[Added by m4 / outside the spec] `SKIP_RAGAS_EVAL` flag** — with `SKIP_RAGAS_EVAL=true` in `.env`,
> `generate_card()` skips the RAGAS evaluation loop (gemini-2.5-pro judge calls, 2~4 seconds and API cost per attempt)
> and uses the `build_card()` result as-is. It is handled the same way as `llm_fallback=True` (D30, no docs),
> but the `llm_fallback` value is not changed (this shows that only the evaluation was skipped and RAG itself ran normally).
> For cost control, to reduce RAGAS call costs during development/testing — the default is `false` (the spec's default behavior is kept).
> Implementation: `_skip_ragas_eval()` in `app/pipeline/learn_pipeline.py`

---

## 7. Phase 2: 3-Agent Pipeline

```
issue + developer_profile
    │
    ▼
Curator Agent (gemini-2.5-flash)
  input:  profile.weak_categories, issue.severity/keyword, past_mistakes, optional hint
  output: { depth, focus, analogy, key_points, card_type, query_fields }
    │
    │ curator_instruction
    ▼
embed_query(curator.query_fields)  ← text-multilingual-embedding-002
    │
    ▼
rag_search()
    │
    └── for attempt in range(3):
            │
            ▼
        Builder Agent (gemini-2.5-flash)
          input:  docs + curator_instruction
          output: card_content
            │
            ▼
        Validator Agent (gemini-2.5-pro + RAGAS)
          faithfulness ≥ 0.7?  answer_relevancy ≥ 0.7?
          output: { passed: bool, reason: str | None }
            │
     ┌──────┴──────────────────────────────┐
     │ passed                               │ failed
     ▼                                      ▼
save curriculum_plan             new Curator instructions based on reason
status='completed'               "low_faithfulness" → hint="narrow_query" → RAG search again
                                 "low_relevancy"    → hint="change_framing" → Builder regenerates
                                 attempt 3 → fallback_card()
```

**Phase 2 retry logic**
```python
if result["reason"] == "low_faithfulness":
    curator_instruction = curator_agent(profile, issue, hint="narrow_query")
    docs = rag_search(embed_query(**curator_instruction["query_fields"]))
elif result["reason"] == "low_relevancy":
    curator_instruction = curator_agent(profile, issue, hint="change_framing")
```

---

## 8. Deciding Card Depth (D18)

```python
# Phase 1 (T10): conditional
# mistake_count = total number of issues this developer (user_id) caused with the same keyword
# No separate table needed — counting by review_issue.user_id is enough
mistake_count = (
    db.query(ReviewIssue)
    .filter(
        ReviewIssue.user_id == user_id,   # this developer only
        ReviewIssue.keyword == issue.keyword
    )
    .count()
)

depth = "deep" if (
    issue.severity in ["critical", "high"] or
    mistake_count >= 3
) else "quick"

# Phase 2: the Curator agent replaces this conditional
```

---

## 9. Automatic Top 3 Selection (D19)

```python
user_id = current_user["sub"]  # JWT sub claim → users.user_id (UUID)

latest_pr = (
    db.query(PullRequest)
    .filter(PullRequest.user_id == user_id)
    .order_by(PullRequest.submitted_at.desc())
    .first()
)

top3 = (
    db.query(ReviewIssue)
    .filter(ReviewIssue.pull_request_id == latest_pr.id)
    .order_by(
        case({"critical": 4, "high": 3, "medium": 2, "low": 1}, value=ReviewIssue.severity).desc()
    )
    .limit(3).all()
)
```

---

## 10. API Specification

> **m4 service URL**: `http://m4:8005` inside docker-compose, `http://localhost:8005` for local development  
> **Authentication**: every endpoint requires the `Authorization: Bearer <JWT>` header (`shared.auth.get_current_user`)  
> **Existing endpoints kept**: `POST /evaluate`, `POST /curriculum` (called by the m1 orchestrator) — no changes

### POST /api/ingest
```
Store review_issue (coding agent → server)
Current state: coding agent not connected → in Phase 1, test by INSERTing directly into the Cloud SQL review_issue table (D34)
```

### POST /api/learn
```
Request:  {}   (no body — user_id is extracted from the JWT)
Response: 202 { scan_id: uuid, plan_ids: [uuid1, uuid2, uuid3] }
  -- scan_id = pull_requests.id (the frontend uses it to poll GET /api/pr/{scan_id})
Duplicate: 200 + existing { scan_id, plan_ids } (D4 ON CONFLICT)
No PR:    404 { detail: "제출된 PR이 없습니다. PR을 먼저 제출해 주세요." }   ("No PR has been submitted. Please submit a PR first.")
  -- on 404 the frontend renders a guidance screen instead of an error (see FRONTEND_SPEC Section 8)

Inside the server:
  JWT Bearer → user_id (users.user_id UUID) → latest PR (read directly from the pull_requests table)
  → top 3 issues by severity (review_issue table — read directly from Cloud SQL)
  → asyncio.gather(*[generate_card(issue) for issue in top3])  # 3 cards in parallel
  → return 202 immediately (gather runs inside the BackgroundTask)
```

### GET /api/pr/{scan_id}
```json
{
  "issues": [{
    "id": "uuid",
    "keyword": "SQL Injection",
    "severity": "critical",
    "plan": {
      "id": "uuid",
      "status": "pending|running|completed|failed",
      "llm_fallback": false,
      "error_message": null,
      "card_content": {},
      "ragas_reason": "low_faithfulness|low_relevancy|null",
      "attempt_count": 2,
      "curator_instruction": {}
    }
  }]
}
```
  -- card_content: present only when status=completed (otherwise null)

### POST /api/complete
```
Request:  { plan_id }
Response: 200 { id, completed_at }
Duplicate completion: idempotent
```

---

## 11. Directory Structure

```
backend/m4/
├── app/
│   ├── __init__.py
│   ├── main.py                    ← existing /evaluate, /curriculum + registers the new /api/* router
│   ├── api/
│   │   └── routes.py              ← /api/learn, /api/pr/{scan_id}, /api/complete (includes top 3 selection)
│   ├── pipeline/
│   │   ├── learn_pipeline.py      ← Phase 1: card type branching + RAG + RAGAS loop
│   │   ├── learn_pipeline_v2.py   ← Phase 2: 3-agent pipeline
│   │   ├── card_router.py         ← Phase 1: defines concept / code_fix fields
│   │   ├── curator_agent.py       ← Phase 2: T11
│   │   └── prompts.py             ← DEEP/QUICK prompts + dynamic prompts based on the curator
│   ├── kms/
│   │   └── search_adapter.py      ← SearchAdapter interface + adapters (D33)
│   ├── models/
│   │   ├── curriculum_plan.py     ← curriculum_plan SQLAlchemy model (new in m4)
│   │   └── review_issue.py        ← review_issue SQLAlchemy model (new in m4)
├── alembic/
│   ├── env.py                     ← existing (based on shared.db.Base)
│   └── versions/
│       ├── 0001_m4_tables.py      ← creates curriculum_plan + review_issue (T1)
│       ├── 0002_curriculum_plan_completed_at.py  ← completed_at (D11)
│       ├── 0003_curriculum_plan_ragas_reason.py  ← ragas_reason (T12/D14)
│       └── 0004_curriculum_plan_curator_instruction_attempt_count.py  ← curator_instruction, attempt_count (T16/D22)
├── tests/
│   ├── test_contract.py           ← existing /evaluate, /curriculum contract tests (kept)
│   ├── test_pipeline.py           ← Phase 1 unit tests (T7)
│   ├── test_api.py                ← API tests (T7)
│   └── test_multiagent_pipeline.py ← Phase 2 integration tests (T15)
├── scripts/
│   ├── embed_kms_docs.py          ← script that embeds KMS documents directly (see Section 19)
│   ├── create_eval_dataset.py     ← TODO-4: creates the RAGAS ground truth
│   └── kms_benchmark.py           ← TODO-4: compares the 3 backends
├── BACKEND_SPEC.md
├── Dockerfile
├── pyproject.toml                 ← ragas, asyncpg, pgvector must be added (missing now)
└── uv.lock
```

> **Packages to add to pyproject.toml (missing now)**:
> ```toml
> dependencies = [
>     # keep existing
>     "fastapi>=0.111.0", "uvicorn[standard]>=0.30.0", "pydantic>=2.7.0",
>     "structlog>=24.2.0", "shared",
>     # new, needed by m4
>     "ragas",
>     "asyncpg",               # async PostgreSQL driver
>     "sqlalchemy[asyncio]",
>     "pgvector",              # Python bindings for pgvector
>     "google-generativeai",   # Gemini API (or langchain-google-genai)
>     "python-jose[cryptography]",  # JWT (already used in shared)
> ]
> ```
> ⚠️ `asyncpg`, `httpx`, `python-dotenv` are already added. `ragas`, `pgvector`, `google-generativeai` must be added before starting T2.

---

## 12. Implementation Task Checklist

### Phase 1 — MVP (in priority order)

- [x] **T1 (P1, ~10min)** — DB schema changes
  - Create curriculum_plan: status, llm_fallback, error_message, UNIQUE(issue_id)
  - Create review_issue: stores coding agent input
  - chunk_embeddings HNSW index: already exists (nothing to add)
  - Check: `psql \d curriculum_plan`

- [x] **T2 (P1, ~20min)** — Build the pipeline
  - learn_pipeline.py: card type router (D16) + RAG retry rule (D15) + BackgroundTasks
  - Check: POST /api/learn → 202, status polling works
  - Implementation confirmed: `learn_pipeline.generate_card`/`route_card_type`/`build_card` are done and `test_pipeline.py` passes — only the checkbox had not been updated

- [x] **T3 (P1, ~15min)** — RAGAS evaluation loop
  - ragas_eval() return value: `{"passed": bool, "reason": None}`
  - for attempt in range(3): → 3 failures → fallback_card(), llm_fallback=True
  - Check: 3 failures → fallback
  - Implementation confirmed: `learn_pipeline.ragas_eval` and the `SKIP_RAGAS_EVAL` flag are done, `test_ragas_all_3_fail_triggers_llm_fallback`/`test_ragas_passes_after_retry_stops_loop` pass — only the checkbox had not been updated

- [x] **T4 (P1, ~10min)** — Apply the JWT authentication dependency
  - Use the `shared.auth.get_current_user` dependency (no separate file needed)
  - Add `Depends(get_current_user)` to each endpoint in `api/routes.py`
  - Extract user_id (UUID) from the JWT `sub` claim
  - Check: 401 for requests without a Bearer token
  - Implementation confirmed: `Depends(get_current_user)` is applied to each endpoint in `routes.py`, and 401 tests such as `test_post_learn_without_token_returns_401` pass — only the checkbox had not been updated

- [x] **T5 (P1, ~5min)** — UNIQUE + ON CONFLICT handling
  - POSTing the same issue_id again → returns the same plan_id
  - Implementation confirmed: ON CONFLICT DO NOTHING handling in `routes.py`, `test_post_learn_duplicate_returns_200_with_existing_plan_ids`/`test_post_learn_race_condition_returns_200_with_winner_plan_ids` pass — only the checkbox had not been updated

- [x] **T6 (P1, ~10min)** — Error handling + storing error_message
  - ⚠️ fallback_card() failure + DB write failure = SILENT GAP → try/except required
  - On failure: status='failed', error_message=str(e)
  - Implementation: added a try/except around the build_card()/fallback_card() calls in `generate_card()` (same pattern as the embed_query timeout),
    and a catch-all try/except around the whole card generation + DB write in `_run_card_generation()` — any exception marks the plan as 'failed'

- [x] **T7 (P1, ~10min)** — Unit tests (Phase 1 P1)
  ```python
  # tests/test_pipeline.py
  test_ragas_all_3_fail_triggers_llm_fallback()
  test_pgvector_empty_result_triggers_fallback()
  test_rag_retries_without_domain_when_results_empty()
  test_embed_query_api_timeout_stores_error_message()
  test_build_card_success_returns_completed_plan()    # ← added: normal card generation path
  test_no_pull_request_returns_404_with_message()     # ← added: new developer without a PR → checks 404 + detail message
  test_build_card_without_code_snippet_uses_metadata_rag()  # ← added: code_snippet=None → metadata search 2 + before_code=null
  test_docs_none_skips_ragas_and_sets_llm_fallback()  # ← added: docs=None skips RAGAS + llm_fallback=True (D4)
  test_depth_is_deep_when_severity_critical()          # ← added: severity=critical → depth="deep" (D18)
  test_get_pr_scan_id_returns_correct_structure()      # ← added: checks the GET /api/pr/{scan_id} response JSON structure

  # tests/test_api.py
  test_duplicate_learn_returns_existing_plan()
  test_complete_duplicate_click_is_idempotent()
  ```
  - Implementation note: in the list above, `test_no_pull_request_returns_404_with_message`, `test_get_pr_scan_id_returns_correct_structure`,
    `test_duplicate_learn_returns_existing_plan` have different names but are already covered equivalently in `test_routes.py` by
    `test_post_learn_no_pr_returns_404` / `test_get_pr_returns_issues_with_plans` /
    `test_post_learn_duplicate_returns_200_with_existing_plan_ids`.
    The two cases that were really missing, `test_depth_is_deep_when_severity_critical` (test_pipeline.py) and
    `test_complete_duplicate_click_is_idempotent` (test_routes.py, calls `_mark_plan_completed` directly to check the idempotent branch),
    were added, going from 27 to 28 tests. Both functions were already implemented correctly, so the new tests were GREEN right away (regression tests).

<!-- So the "find pull_requests → select top 3" pipeline has to be built separately in T9 -->
- [x] **T9 (P1, ~20min)** — Web page popup modal + automatic top 3 selection
  - Server: latest PR → top 3 by severity selection logic (see the code in Section 9 above)
  - Check: click Yes in the popup → 3 cards are shown
  - Progress: the server (`_find_latest_pr_id`/`_find_top3_issues`) and the frontend popup (`LearningModal`/`LearningPage` — the modal opens automatically and closes with Yes/No) are done.
    The frontend API integration was split into 3 TDD slices, all done (FRONTEND_SPEC Section 2/3/10):
    - [x] Slice 1 — clicking "Yes" → calls `m4Api.post('/api/learn', {})` + shows a loading state.
      Created `pages/learning/lib/m4Api.ts` (separate axios instance, JWT interceptor, `VITE_M4_URL` base).
      Added a RED→GREEN test to `LearningPage.test.tsx` that mocks m4Api with `vi.mock` (24/24 pass in total)
    - [x] Slice 2 — polling `GET /api/pr/{scan_id}` (every 2 seconds, independent status per issue, stops when all are in a terminal state).
      Created `pages/learning/hooks/useLearningApi.ts` (recursive `setTimeout`, tested with `renderHook`+`vi.useFakeTimers`)
    - [x] Slice 3 — rendering completed cards (`LearningCard`/`CodeBlock`) + automatic `POST /api/complete`.
      Created `pages/learning/components/LearningCard.tsx`/`CodeBlock.tsx`; `LearningPage` subscribes to `useLearningApi().issues` and renders the card list (35/35 pass in total)
    - [x] Slice 4 — guidance screen when `POST /api/learn` fails (completes the "No PR guidance"/"other errors" part of FRONTEND_SPEC Section 8).
      `handleConfirm` had no try/catch, so on failure the page was stuck at "Generating your learning cards..." — fixed.
      404 (no PR) shows the "No PRs submitted yet" guidance; anything else (network/500, etc.) shows the general error
      "Something went wrong while loading your learning cards / Please try again shortly" (37/37 pass in total)
  - [x] CORS — added `CORSMiddleware` to `app/main.py` (FRONTEND_SPEC Section 0: m4Api does not go through the api-core proxy
    and makes direct cross-origin calls from `localhost:5173` → `localhost:8005`; without the middleware the
    preflight (OPTIONS) was blocked with 405, causing `net::ERR_FAILED` in the browser — fixed.
    Allowed with `allow_origins=["http://localhost:5173"]` (backend 40/40 pass in total)

- [x] **T10 (P2, ~10min)** — Card depth personalization, Phase 1
  - depth conditional (D18) + DEEP_CARD_PROMPT / QUICK_CARD_PROMPT templates
  - Check: severity=high → DEEP / severity=low + mistake_count<3 → QUICK
  - Implementation note: split into `learn_pipeline.DEEP_CARD_PROMPT`/`QUICK_CARD_PROMPT` templates so the Builder Agent instructions change with depth
    (DEEP is designed "not to add more information, but to build real understanding step by step from the basics, with analogies and examples" — for repeated mistakes it explains "again, more simply" rather than "harder").
    Lowered the D18 mistake_count threshold from 7 to 3 (decided after discussion). Added `test_depth_is_deep_when_severity_high`,
    `test_depth_is_quick_when_severity_low_and_mistake_count_below_threshold`, `test_depth_is_deep_when_mistake_count_reaches_threshold`,
    `test_build_card_uses_deep_prompt_template_when_depth_is_deep`, `test_build_card_uses_quick_prompt_template_when_depth_is_quick`; TDD RED→GREEN confirmed (33/33 pass)

### Phase 2 — Multi-Agent (after Phase 1 is complete)

- [x] **T11 (~30min)** — Curator agent (new pipeline/curator_agent.py)
  - Done: `curator_agent(profile, issue, hint=None)` — returns `{depth, focus, analogy, key_points, card_type, query_fields}` JSON as in the D22 contract
  - Defined the `DeveloperProfile` TypedDict (weak_categories, past_mistakes), `CURATOR_PROMPT`/`CURATOR_MODEL_NAME` (gemini-2.5-flash)
  - D26 retry strategy — adds different re-instruction text to the prompt for hint="narrow_query" (low_faithfulness)/"change_framing" (low_relevancy)
  - 6 new tests in `tests/test_curator_agent.py` (mock-based) — 39/39 pass in the full suite
- [x] **T12 (~15min)** — Activate the RAGAS reason field
  - Done: added the `_ragas_reason(faithfulness_score, relevancy_score)` helper — "low_faithfulness" if faithfulness is below the bar (takes priority),
    "low_relevancy" if relevancy is below the bar, None if both pass
  - `ragas_eval()` returns `reason`, and `generate_card()` stores the reason of the last attempt in the RAGAS retry loop in `curriculum_plan.ragas_reason`
  - DB: added the `curriculum_plan.ragas_reason TEXT` column + wrote and applied the Alembic migration `0003_curriculum_plan_ragas_reason.py`
  - `_plan_json`/`_run_card_generation` in `routes.py` expose `ragas_reason` as-is
  - New `tests/conftest.py` (blocks the SKIP_RAGAS_EVAL leak from .env with an autouse delenv), TDD RED→GREEN confirmed (47/47 pass in total)
  - Retry strategy branching (D26 — passing reason to curator_agent `_retry_hint`) is done in T13 together with the curator_agent integration
- [x] **T13 (~15min)** — Curator-based RAG field selection (replaces the D15 rule) + RAGAS retry strategy branching (D26 — ragas_reason → curator_agent `_retry_hint`)
  - Done: `generate_card(issue, adapter, mistake_count=0, profile: DeveloperProfile | None = None)` —
    instead of the fixed D15 search text (`build_search1/2/3_text`), the RAG search text comes from the
    `query_fields` (보안/코딩컨벤션/코드성능검증) chosen by `curator_agent(profile, issue)`. Without a `profile`, it is called with an empty profile
    (`weak_categories=[]`, `past_mistakes=[]`)
  - `curator_agent.py`: added `sub_category`/`code_context`/`code_snippet` (300 character limit)/
    `programming_language`/`framework`/`framework_version` to the prompt — so the Curator can use the same issue fields
    that D15 used for each search category. Made the `query_fields` schema concrete: `"object"` (abstract) →
    `{"보안": str, "코딩컨벤션": str, "코드성능검증": str}`
  - D26 retry branching: added `_RETRY_HINT_BY_REASON = {"low_faithfulness": "narrow_query", "low_relevancy": "change_framing"}`.
    Inside the RAGAS retry loop (max 3, T3), when attempts 1 and 2 fail, `curator_agent` is called again with the hint
    that matches `ragas_reason` → embed the new `query_fields` and search RAG again → use them in the next attempt. After the third failure
    it goes straight to `fallback_card()` without another call (total curator_agent calls = 1 initial + up to 2 retries)
  - `routes.py`: added `_build_developer_profile(session, user_id)` — from this developer's review_issue history,
    the 5 most recent keywords become `past_mistakes`, and every `sub_category` repeated 2 or more times becomes `weak_categories`.
    Empty profile without a `user_id`. `_run_card_generation` passes it as `generate_card(..., profile=profile)`
  - New tests: 1 in `test_curator_agent.py`, 5 in `test_pipeline.py` (3 for the curator integration + 2 for D26 retry hints),
    2 in `test_routes.py`. TDD RED→GREEN confirmed (55/55 pass in total)
- [x] **T14 (~20min)** — Add the curator_instruction parameter to build_card() (additive)
  - Done: `build_card(..., curator_instruction: dict | None = None)` — new parameter (D23, backward compatible).
    With a `curator_instruction`, `_format_curator_guidance()` formats `focus`/`analogy`/`key_points` into
    a "Curator 지시" (Curator instructions) section and adds it to `_CARD_PROMPT_BODY` (the new `{curator_guidance}` slot).
    With `None` it is an empty string — identical to the previous prompt (backward compatible)
  - `fallback_card(..., curator_instruction: dict | None = None)` takes the same parameter and passes it to `build_card()`
  - All 3 places in `generate_card()` that call `build_card`/`fallback_card` (skip path, RAGAS loop, fallback after 3 failures)
    receive the `curator_instruction` at that point (including the value updated by retries)
  - `depth`/`card_type` are still decided by `determine_depth()`/`route_card_type()` — D18/D16 kept as-is (additive scope)
  - 5 new tests in `test_pipeline.py` (2 for builder prompt included/omitted + 3 for the generate_card integration). TDD RED→GREEN confirmed (60/60 pass in total)
- [x] **T15 (~20min)** — Phase 2 integration tests (5)
  - Done: new `tests/test_multiagent_pipeline.py` — integration tests that mock only `genai.GenerativeModel`/`embed_query`
    and run everything else through the real code path (curator_agent → `_embed_query_fields`/rag_search → build_card →
    ragas_eval → D26 retry → `_run_card_generation`).
    Logic already covered by function-level mocks in `test_pipeline.py`/`test_curator_agent.py`/`test_routes.py`
    is not repeated; only the real connections between modules are checked
  - happy path e2e (real curator/RAG/builder connection), D26 narrow_query retry e2e (confirms curator_agent is
    called again + 6 searches with the new query_fields), Bug B regression (empty query_field → the real
    `PgvectorAdapter.search()` gives `llm_fallback=True` without a DataError), route persist e2e
    (`_run_card_generation` records the real generation result in the plan correctly), Bug A regression
    (curator_agent timeout → `_generate_one` sets `plan.status="failed"`)
  - These are a regression safety net on top of an implementation that already worked (T11~T14 + Bug A/B), so all 5 were
    GREEN immediately without RED — 71/71 pass in total. No production code changes
- [x] **T16 (~15min)** — Phase 2 DB migration
  - Done: new `alembic/versions/0004_curriculum_plan_curator_instruction_attempt_count.py` —
    adds the `curator_instruction JSONB` (nullable) and `attempt_count INTEGER NOT NULL
    DEFAULT 0` columns to `curriculum_plan` (0002/0003 were already used for completed_at/ragas_reason, so it became 0004)
  - Mapped both columns in `app/models/curriculum_plan.py` (added the `Integer` import)
  - Every `CurriculumPlan` returned by `generate_card()` (`learn_pipeline.py`) records `curator_instruction`
    (the last Curator instruction used to generate the card) and `attempt_count` (number of build_card attempts: first success=1,
    success after D26 retries=2/3, replaced by fallback_card=3, embed_query timeout=0)
  - `_run_card_generation` copies both fields to the pending plan, and the placeholders (`None`) in `_plan_json()` are
    replaced by real values → exposed in the `GET /api/pr/{scan_id}` response
  - 6 new tests (4 in `test_pipeline.py`, 2 in `test_routes.py`), 77/77 pass in total

- [x] **T17 (~15min)** — AgentHarness/LangSmith integration (Phase 1, for generate_card)
  - With T3, generate_card() meets 3 of the 4 Agent criteria (GLOBAL_AGENT_RULE.md §1-2: selectively calling 2 or more tools + quality evaluation and retry + conditional branching) → §7-2 requires wrapping it in AgentHarness
  - Done: in `_generate_one()` (`routes.py`), the `generate_card(...)` call is wrapped in `shared.harness.AgentHarness`
    — with `trace_id=new_sub_trace(f"pr_{issue.pull_request_id}", "generate_card")`,
    `agent_name="generate_card"`, `task_id=str(plan_id)`, `db_session_factory=session_factory`,
    `__aenter__`/`__aexit__` UPSERT `status='running'`/`'success'`/`'fail'` into `agent_traces`
  - `GENERATE_CARD_TIMEOUT_SECONDS = GEMINI_TIMEOUT_SECONDS * 2 * 3 = 360` (up to 3 D26 attempts ×
    up to 2 Gemini calls each, based on `GEMINI_TIMEOUT_SECONDS=60` from Bug A) — passed as `AgentHarness(timeout=...)`
    and run with `harness.run(generate_card, issue, adapter, mistake_count=..., profile=...)`
  - TimeoutError is not caught inside the `async with AgentHarness(...)` block; it propagates to `__aexit__`
    so that `agent_traces` records `status='fail'`, and then the existing outer `except Exception`
    turns it into `plan.status="failed"` + `error_message` (§7-4)
  - 2 new tests (`test_routes.py`) — check the AgentHarness kwargs and delegation to `harness.run()` +
    check that TimeoutError propagates to `__aexit__` (`_FakeAgentHarness` double). 79/79 pass in total
  - Checking traces on the LangSmith dashboard needs a separate check with `USE_MOCK_LLM=false` + a real LangSmith connection (out of scope)

---

## 13. Parallel Work Order

```
Lane A: DB migration (T1)                            — first, on its own
Lane B: pipeline/ (T2, T3, T6, T10)                  — after Lane A
Lane C: api/ + auth (T4, T5, T9)                     — after Lane A, in parallel with Lane B
Lane D: tests/ (T7)                                   — after Lanes B + C

Order: Lane A → [Lane B + Lane C in parallel] → Lane D
```

---

## 14. Failure Cases

| Code path | Failure scenario | Error handling | Notes |
|---------|-------------|------------|------|
| embed_query() | Gemini API timeout | Handled in T6 | error_message stored |
| rag_search() | 0 pgvector results | fallback | llm_fallback=True |
| ragas_eval() | All 3 attempts fail | fallback_card() | llm_fallback=True |
| build_card() | gemini-2.5-flash API error | Handled in T6 | generate_card() try/except → status='failed' + error_message |
| fallback_card() | gemini-2.5-pro API error | Handled in T6 | Wrapped together with build_card() in the same try/except (last safety net) |
| DB write | PostgreSQL connection lost | Handled in T6 | _run_card_generation() catch-all try/except → status='failed' + error_message |
| /api/learn duplicate | Same issue_id clicked again | D4 ON CONFLICT | Redirects to the existing plan |
| curator_agent() (Phase 2) | gemini-2.5-flash timeout | Phase 1 style fallback | — |
| Curator re-instruction loop (Phase 2) | reason repeats forever | Limited to 3 attempts | — |

---

## 15. Security Risks

| Risk | Severity | Solution |
|-------|--------|-------|
| user_id sent in plain text | HIGH | GitHub OAuth (TODO-2) |
| POST /api/learn CSRF | MEDIUM | SameSite cookie + CSRF token |
| LLM prompt injection (code_snippet) | MEDIUM | Length limit + separate system prompt |
| Trusting Curator output (Phase 2) | MEDIUM | Validate length/allowed values for each curator_instruction field |
| scan_id/plan_id enumeration attack | LOW | UUIDs are enough |
| doc_chunk source_url XSS | LOW | Escape when rendering (handled in the frontend) |

---

## 16. TODOs Required Before Production

| Item | Depends on | Details |
|-----|--------|------|
| TODO-1: Check the KMS embeddings | After T1 | Check that the directly embedded documents are stored correctly in `chunk_embeddings` and that the category filter works. `SELECT DISTINCT metadata->>'category' FROM chunk_embeddings;` |
| TODO-2: Connect the coding agent | When entering Phase 2 | Connect `POST /api/ingest` to the real coding agent. See the integration path in Section 19 |
| TODO-3: Curator agent | After T10 | Entry point to T11~T16 |
| TODO-4: Evaluate KMS search backends | After TODO-1 | pgvector vs FTS vs Hybrid — swapped through SearchAdapter (D33) |
| TODO-5: Connect the m0 KMS system | After m0 is stable | Replace the current direct embedding with the m0 pipeline. See the integration path in Section 19 |

---

## 17. Additive Extension Guarantee (No Rewrite From Phase 1 → Phase 2)

| Phase 1 code | Phase 2 change | How |
|-------------|-------------|------|
| `ragas_eval() → reason=None` | `reason="low_faithfulness"\|"low_relevancy"` | Fill in the value |
| `build_card(query, depth)` | `build_card(query, curator_instruction=ci)` | Add a parameter |
| `issue.category → card_type` | `curator.card_type` | Remove the conditional + add the Curator |
| `mistake_count >= 7 → depth` | `curator.depth` | Remove the conditional + add the Curator |
| `rag_search(fixed_fields)` | `rag_search(curator.query_fields)` | Remove the rule + add the Curator |

---

## 18. Performance Bottlenecks

```
Phase 1:
  1 RAGAS run = 2-3 gemini-2.5-pro calls ≈ 2-4 seconds
  3 failures: up to 12 seconds + 1 second fallback = up to 13 seconds
  → solved with async + polling (D2)

  Without a pgvector index: O(n) scan
  → solved with an HNSW index (D9, T1)

  BackgroundTasks has limited parallelism with a single worker
  → Celery planned for Phase 2

Extra cost in Phase 2:
  Curator (gemini-2.5-flash): about +$0.0001 per card (acceptable)
  3 cards in total: ~$0.0003 extra
```

---

## 19. Integration Paths With Other Modules

### 19-1. Current State (During Phase 1 Development)

| Data | How it is accessed now | How it will be connected later |
|--------|-------------|----------------|
| `pull_requests` | **Read directly from the real DB** — shared PostgreSQL, already created by api-core alembic | No change |
| `users.user_id` | **JWT sub → users table lookup** — real DB available | No change |
| Coding agent input (`review_issue`) | **Direct INSERT into Cloud SQL** — test data inserted in Cloud SQL Studio (D34) | `POST /api/ingest` connected to the real coding agent (TODO-2) |
| KMS documents (`chunk_embeddings`) | **Direct embedding** — m4 embeds documents itself with `scripts/embed_kms_docs.py` | Replaced after the m0 KMS pipeline is stable (TODO-5) |

### 19-2. Test Data — Coding Agent Input (Direct INSERT Into Cloud SQL)

```sql
-- Run in Cloud SQL Studio
-- Replace pull_request_id and user_id with real values
INSERT INTO review_issue (
    pull_request_id, user_id, github_id, agent,
    severity, keyword, sub_category, code_context,
    code_snippet, suggestion, programming_language,
    framework, framework_version, name_of_function
) VALUES (
    '04ad1ffc-d3f8-4576-b0aa-5f...',  -- look up in the pull_requests table
    'c4cdf4aa-9e02-408e-b990-e...',   -- look up in the users table
    'test-dev', 'security_scan',
    'critical', 'SQL Injection', 'input validation',
    'product search — user input inserted directly into the query',
    'def search(kw):\n    return db.execute(f''SELECT * FROM products WHERE name={kw}'')',
    'Use a parameterized query',
    'Python', 'FastAPI', '0.104.0', 'search_products'
);
```

---

### 19-3. Direct KMS Embedding — Temporary Method Before Connecting m0

**What to use right now (without m0):**

```python
# scripts/embed_kms_docs.py
# Insert documents directly into chunk_embeddings without going through the m0 KMS system

import asyncpg
import os

# Embedding model to use (based on EMBEDDING_PROVIDER in .env)
# Ollama: EMBEDDING_PROVIDER=ollama, OLLAMA_EMBEDDING_MODEL=bge-m3 (1024 dimensions)
# Gemini: google-generativeai text-multilingual-embedding-002
# → must have the same dimension as the existing chunk_embeddings.embedding

SAMPLE_DOCS = [
    {
        "content": "Always use parameterized queries to prevent SQL injection.",
        "metadata": {"category": "보안", "source": "m4-direct-embed"},
    },
    {
        "content": "Writing safe queries with SQLAlchemy in FastAPI: session.execute(select(User).where(User.id == user_id))",
        "metadata": {"category": "코딩컨벤션", "source": "m4-direct-embed"},
    },
    # ... more documents
]

async def embed_and_insert(docs: list[dict]):
    """Embed documents, then insert them directly into chunk_embeddings."""
    conn = await asyncpg.connect(os.environ["POSTGRES_URL"])
    for doc in docs:
        vector = await get_embedding(doc["content"])  # embedding function (implement for your model)
        chunk_id = str(uuid.uuid4())
        # insert into the chunks table first (FK constraint)
        await conn.execute("""
            INSERT INTO chunks (chunk_id, doc_id, chunk_type, content, trace_id)
            VALUES ($1, $2, 'child', $3, 'm4-seed')
        """, chunk_id, "00000000-0000-0000-0000-000000000001", doc["content"])
        # insert the vector + metadata into chunk_embeddings
        await conn.execute("""
            INSERT INTO chunk_embeddings (chunk_id, embedding, model_name, content, metadata)
            VALUES ($1, $2::vector, $3, $4, $5)
        """, chunk_id, vector, "bge-m3", doc["content"], json.dumps(doc["metadata"]))
    await conn.close()

# Run: python scripts/embed_kms_docs.py
```

> **Note**: the script above needs a dummy doc_id for the `documents` table FK.  
> Or insert a dummy row into the `documents` table first, then go chunks → chunk_embeddings.

---

### 19-4. m0 KMS Integration — How to Connect It Later

When m0 is stable, replace the direct embedding in `embed_kms_docs.py` with the m0 pipeline.

```
Current method (without m0):
  m4 embeds directly → inserts directly into the chunk_embeddings table

After connecting m0:
  1. m0 POST /ingest or the document upload UI → m0 chunks + embeds → stored in chunk_embeddings
  2. m4 rag_search() only reads chunk_embeddings → no code changes
  3. Check that the metadata category values match the ones m0 sets when embedding

Integration checklist:
  □ m0 stores the 'category' key in chunk_embeddings.metadata
  □ category values match '보안', '코딩컨벤션', '코드성능검증'
  □ the embedding dimension (vector column length) is the same
  □ dummy data inserted by embed_kms_docs.py is cleaned up
```

---

### 19-5. Coding Agent Integration — How to Connect It Later

```
Current method (direct INSERT into Cloud SQL):
  INSERT test data directly into the review_issue table in Cloud SQL Studio
  → with a real pull_request_id and user_id (looked up in the pull_requests table)

After connecting the coding agent:
  1. The coding agent calls POST /api/ingest when PR analysis finishes
  2. m4 stores the data in the review_issue table
  3. Real issues are read from the DB (existing code unchanged)

POST /api/ingest integration checklist:
  □ the JSON schema sent by the coding agent matches the Section 4 schema
  □ review_issue.severity values are checked ('critical'/'high'/'medium'/'low')
  □ the authentication method is confirmed: JWT Bearer token or internal service token
```

---

## 20. Cloud SQL Table List (All)

### Existing Tables (m4 Only Reads)
| Table | Owner module | How m4 uses it |
|--------|----------|-------------|
| `pull_requests` | api-core | Finds the latest PR (read-only) |
| `users` | api-core | Checks user_id (read-only) |
| `chunk_embeddings` | m0/m4-seed | RAG search (read-only) |

### Tables Created in T1 (Owned by m4)
| Table | Purpose |
|--------|------|
| `review_issue` | Stores coding agent input. For now, INSERTed directly in Cloud SQL Studio |
| `curriculum_plan` | Stores agent results (learning cards). The whole card is stored in card_content JSONB |

### Tables That Still Need to Be Created (Migration in Section 12 T1-2)

#### `ragas_eval_log` — RAGAS evaluation result log
```sql
CREATE TABLE ragas_eval_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id UUID NOT NULL REFERENCES curriculum_plan(id) ON DELETE CASCADE,
    attempt_number INTEGER NOT NULL,          -- attempt 1, 2 or 3
    faithfulness FLOAT,                       -- RAGAS faithfulness score
    answer_relevancy FLOAT,                   -- RAGAS answer_relevancy score
    passed BOOLEAN NOT NULL,                  -- whether it passed the threshold (0.7)
    reason TEXT,                              -- Phase 2: "low_faithfulness" | "low_relevancy"
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
```
> Purpose: later RAGAS performance comparison, threshold tuning, analysis of how often the fallback happens

#### `kms_search_log` — RAG search query log
```sql
CREATE TABLE kms_search_log (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    plan_id UUID NOT NULL REFERENCES curriculum_plan(id) ON DELETE CASCADE,
    search_type INTEGER NOT NULL,             -- 1, 2, 3 (type of search)
    query_text TEXT NOT NULL,                 -- query string passed to embed_query()
    category TEXT NOT NULL,                   -- 보안 | 코딩컨벤션 | 코드성능검증
    result_count INTEGER NOT NULL,            -- number of chunks returned
    top_similarity FLOAT,                     -- similarity score of the top result
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
```
> Purpose: TODO-4 RAG backend comparison (pgvector vs FTS vs Hybrid), search quality monitoring
