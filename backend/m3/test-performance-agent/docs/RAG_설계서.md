# 🔍 Dev3 Internal Convention RAG — Design Document (Option B · Self-Sufficient · Authoritative)

> ⭐ **This file is the single authoritative source for the RAG design.** (Handoff §3 is only a summary; the details are here.)
> This document = the implementation blueprint. Claude in VS Code only needs to implement it with TDD based on this document.
> LLM = standardized on Gemini 2.5 Flash. Embeddings = **BGE-M3 (free, 1024 dimensions)**. Vector DB = **my GCP Postgres + pgvector**.

> ### 🔄 Architecture Change History — Option A → Option B (2026-06-03)
> The original design (Option A) was to **"delegate to the Dev1 KMS search API"**. However, as the upstream layers (orchestrator, API)
> were removed, it switched to **Option B = "self-sufficient"**:
> - **Dev3 itself** embeds the convention documents with BGE-M3 → **stores them in my pgvector table**.
> - At runtime, **Dev3 itself** embeds the issue with BGE-M3 → **pgvector performs cosine search inside the DB** → top-k.
> - **Absolute rule: storage embedding model == retrieval embedding model (both BGE-M3).** → Enforced structurally through a shared `embedder.py`.
> - The **signature and return type of `search_convention()` are unchanged** → `augment.py`, `llm_refiner` and R8 are **left untouched** (only the internals are replaced).
> - Risks 3 and 4 are **kept as is**; only risks 1 and 2 are updated to "perform directly + enforce an identical model".

---

## ⚠️⚠️ The Four Major Risks Found Through Design Review + Confirmed Solutions (Most Important — Read First)

> Pitfalls found while reviewing the draft design. **These solutions must be followed.** If not, things will break in production.

| # | Risk | Why it breaks | ✅ Confirmed solution (Option B) |
|---|---|---|---|
| **1** | **Storage/retrieval model mismatch** | If the embedding model (or its version) differs between loading and retrieval, the vector spaces diverge and **retrieval becomes entirely wrong** | **Standardize storage = retrieval on BGE-M3**, and place the embedding function **in one place, `rag/embedder.py`**, so the loading script and the retriever **share the same `embed()`**. Changing the model requires editing only one place |
| **2** | **Tight coupling to the table schema** | If dimensions, columns and table names are hardcoded in many places, changing them breaks things without warning | **Single ownership of the `convention_embeddings` table (Dev3)** + the DDL/dimension (`vector(1024)`) concentrated in one module. Idempotent via `CREATE EXTENSION IF NOT EXISTS vector` |
| **3** | **Natural-language parsing of quantitative values (the most dangerous)** | Parsing 0.9 from a sentence like "90% required for new code, 80% for legacy"? An LLM/regex malfunction → **PR pass/fail verdicts break = disaster** | **Quantitative rules are never extracted via RAG.** They are **structured** in `config/conventions.py`. RAG (natural language) is used **only for qualitative content (explanations, guidance)** *(same as Option A; retained)* |
| **4** | **Vector search quality with short keywords** | Sending only the two words "N+1" makes vector search match the wrong documents | Use **the entire issue message** as the query. The full "N+1 query: a DB call is repeated inside a loop" becomes the search query *(same as Option A; retained)* |

### Core Principles Changed by These Four
```
Quantitative criteria (coverage %, etc.)  → RAG ❌  →  structured in config/conventions.py ✅   (risk 3)
Qualitative guidance (explanations, patterns) → RAG ✅ (limited to comment citations)
Embedding, storage and retrieval          → performed directly by Dev3 ✅  →  but storage = retrieval model (BGE-M3) enforced   (risks 1 and 2)
Search query                              → keywords ❌  →  the entire issue message ✅          (risk 4)
```

> **In short, the role of RAG is narrowed to "enhancing qualitative comments".** The quantitative criteria that determine PR verdicts stay outside RAG (structured data).

---

## 0. One-Line Definition

> When evaluating a new developer's PR, **search the internal coding convention documents** and weave "our team's way + internal guidance" into the comment. The evaluation criteria (quantitative values such as coverage %) are aligned through `config/conventions.py`, not RAG. → Dev3 goes from a "general-purpose tool" to "a reviewer dedicated to our company".

---

## 1. ⚠️ What Is Needed Before Starting (Prerequisite Data) — Why We Cannot "Just Start"

RAG works only **when there are documents to search**. Those documents do not exist yet. So, in sequence, **storage (preparing and loading documents) comes first**.

### 1.1 Internal Convention Documents to Create (the Raw Material) — Paired with the Six Detectors
Descriptive content (explanations, patterns) only. **Numbers (coverage %) are not parsed even if included in the documents — quantitative values live in `config/conventions.py`** (risk 3).

| Document | Paired detector | Content (descriptive examples) |
|---|---|---|
| **Coverage guide** | TEST-001 | "Changes without tests must not be merged", "Be especially thorough with payments and authentication" (specific % values in config) |
| **Missing tests guide** | TEST-004 | "Unit tests are mandatory for public functions", naming/placement rules |
| **Edge case guide** | TEST-003 | "Always test null, empty, negative and boundary values", our team's checklist |
| **N+1 guide** | PERF-002 | "No DB calls inside loops; selectinload is the standard", response when found |
| **Complexity guide** | PERF-001 | "Review is mandatory for O(n²) and above", flattening/data structure patterns |
| **Memory guide** | PERF-003 | "Beware of unbounded accumulation in global collections", cache expiry patterns |

> **MVP**: write the documents above as short Markdown. If there are no real internal documents, start with public materials (Google Style Guide, etc.) + team-agreed values.

### 1.2 What Dev3 Must Provide Itself (Option B — Performed Directly)
- 🔧 **BGE-M3 embeddings** — `SentenceTransformer("BAAI/bge-m3")` from `sentence-transformers`. About 2GB, runs on CPU (fine, since there are few documents). Concentrated in one place, `rag/embedder.py` (absolute rule).
- 🔧 **pgvector table** — `convention_embeddings` (`vector(1024)`) in my GCP Postgres. Requires `CREATE EXTENSION IF NOT EXISTS vector`.
- 🔧 **Loading script** — chunks the §1.1 documents → `embed()` → INSERT into the table (once, in advance).
- ✅ **Gemini 2.5 Flash** — already used for comment generation (R8 complete).
- ✅ **`config/conventions.py`** — quantitative rules (R3 and R4 complete, risk 3).

### 1.3 Conclusion
Option B is a **self-sufficient retrieval and application layer** that does not depend on an external KMS. Dev3 itself (1) writes the documents, (2) embeds them with BGE-M3 and stores them in its own table, (3) searches them, and (4) cites them in comments. However, **storage and retrieval must use the same model** (risk 1).

---

## 2. Overall Flow (Three RAG Stages — Option B)

```mermaid
flowchart TD
    subgraph STORE["③ Store (once, in advance)"]
        DOC["Write internal convention documents<br/>(paired with the six detectors)"] --> EMB1["embedder.embed()<br/>BGE-M3"]
        EMB1 --> TBL["convention_embeddings<br/>(my GCP pgvector)"]
    end

    subgraph RETRIEVE["① Retrieve (per PR)"]
        ISSUE["Detected issue"] --> QUERY["Search query<br/>(the entire issue message)"]
        QUERY --> EMB2["embedder.embed()<br/>BGE-M3 (same as storage!)"]
        EMB2 --> SEARCH["pgvector cosine search<br/>(inside the DB, top-k)"]
        SEARCH --> DOCS["Top-k relevant document chunks<br/>+ score (= 1 - distance)"]
    end

    subgraph AUGMENT["② Augment (per PR)"]
        DOCS --> CMT["Cited in the Gemini comment<br/>(augment, llm_refiner — unchanged)"]
    end

    TBL -.stored vectors.-> SEARCH
    EMB1 -.share the same function (absolute rule).-> EMB2
```

---

## 3. ③ Store Design — Performed Directly by Dev3 (Reflecting Risks 1 and 2)

### Tasks
1. Write the §1.1 documents (Markdown).
2. **B0**: confirm/install the pgvector extension in GCP Postgres (`CREATE EXTENSION IF NOT EXISTS vector`).
3. **Create the `convention_embeddings` table** — a `vector(1024)` column + metadata (doc_title, source_url, content).
4. **Run the loading script** — document chunks → `embedder.embed()` → INSERT.

### Table (Example)
```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS convention_embeddings (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    doc_title  text NOT NULL,
    source_url text DEFAULT '',
    content    text NOT NULL,
    embedding  vector(1024) NOT NULL   -- BGE-M3
);
```
> ⚠️ The dimension (1024) and model (BGE-M3) **must be identical for storage and retrieval** (risk 1). Both go through `rag/embedder.py`.

---

## 4. ① Retrieve Design — Direct pgvector Search by Dev3 (Reflecting Risks 1, 2 and 4)

### 4.1 Building the Search Query (Reflecting Risk 4)
Keywords only ❌ → use **the entire issue message** as the query.

| Issue | Search query (the entire message) |
|---|---|
| N+1 | "N+1 쿼리: 루프 안에서 DB 호출이 반복됩니다" ("N+1 query: a DB call is repeated inside a loop") |
| Coverage | "테스트 라인 커버리지 26.7% < 기준 80%" ("Test line coverage 26.7% < threshold 80%") |

> The queries remain in Korean because the issue messages and convention documents are in Korean.

### 4.2 Retrieval — Query Embedding + pgvector Cosine Search (Performed Directly, Same Model)
```python
# rag/retriever.py (rewritten for Option B) — the signature and return type are the same as Option A!
def search_convention(query_text: str, top_k: int = 3) -> list[dict]:
    """The entire issue message (risk 4) → BGE-M3 embedding → pgvector cosine search.

    Returns: [{content, doc_title, source_url, score}, ...] (empty list if none).
    score = 1 - cosine distance (higher = more similar). Results below RAG_SCORE_MIN are removed (hallucination prevention).
    No POSTGRES_URL / model load failure / exception → empty list (standard fallback).
    """
    # 1) embedder.embed([query_text]) → 1024-dimensional vector  (the same function as storage!)
    # 2) SELECT content,doc_title,source_url, 1-(embedding <=> %s) AS score
    #    FROM convention_embeddings ORDER BY embedding <=> %s LIMIT top_k
    # 3) return only score >= RAG_SCORE_MIN
```
> ⚠️ Uses **the same `embed()`** as storage (risk 1). pgvector `<=>` = cosine distance.
> External dependencies (model, DB) are **fully isolated with mocks** in tests.

### 4.3 Hallucination Prevention (Risk and Integrity) — Same as Option A; Retained
- Search results with **score < RAG_SCORE_MIN (0.5)** → removed ("no relevant internal documents").
- If there is no DB, model or document → **empty result → industry-standard fallback** (no fabricated documents).

---

## 5. ② Augment Design — ⭐ No Changes (Interface Unchanged)

### ⓐ Reflecting Evaluation Criteria (Quantitative) — Not RAG; Structured Data (Risk 3) — Complete (R3, R4)
`COVERAGE_RULES` + `threshold_for()` in `config/conventions.py`. When the team changes the criteria, only this dict is edited. **Natural-language parsing via RAG is strictly prohibited.**

### ⓑ Citation in Comments (Qualitative) — Complete (R7, R8); Unchanged in Option B
- `format_context()` and `augment_issues()` in `rag/augment.py` → populate `Issue.rag_context`.
- `pr-comment-agent/llm_refiner.py` cites `rag_context` in the prompt.
- **Option B changes only the inside of the retriever, so not a single line of this layer changes** (identical return type guaranteed).

---

## 6. Module Structure (Option B)

```
test-performance-agent/
├── config/conventions.py     # ✅ complete — quantitative rules (structured, risk 3)
└── rag/
    ├── embedder.py           # 🆕 BGE-M3 embed() — shared by storage and retrieval (absolute rule, risk 1)
    ├── load_conventions.py   # 🆕 documents → embed → INSERT into convention_embeddings (once)
    ├── retriever.py          # 🔄 rewritten — query embed + pgvector cosine search
    └── augment.py            # ✅ unchanged — search results → rag_context formatting (qualitative only)
```

### Middleware Role (Unchanged)
```
Detector → DTO (Issue) → [RAG middleware] retriever (search) → augment (populate rag_context) → llm_refiner (comment citation)
```
- The output contract (AgentOutput) is **unchanged**. Issue.rag_context (optional field) stays as is.

---

## 7. Implementation Order (TDD) — 100% Isolated Tests (Without the Model or DB)

> Unit tests must run without the real model/DB — BGE-M3 and psycopg2 are fully mocked.

| Task | Content | Isolated test (mock) |
|---|---|---|
| **B0** | Confirm the pgvector extension exists (`CREATE EXTENSION IF NOT EXISTS vector` in the DDL) | — (coordination/confirmation) |
| **B1** | `rag/embedder.py` — BGE-M3 `embed(texts)->list[vector]` (shared, single source) | Mock the model → verify the interface, 1024 dimensions and batching |
| **B2** | `convention_embeddings` DDL + ensure function (following persist's `ensure_*` pattern) | Mock conn → verify the extension + table DDL are executed |
| **B3** | `rag/load_conventions.py` — documents → `embed()` → INSERT | Mock embed and conn → verify N chunk INSERTs, **confirm embedder.embed is called (absolute rule)** |
| **B4** | Rewrite `rag/retriever.py` — query embed → pgvector cosine → {content,...,score} | Mock embed and conn → verify return type, ordering, top_k, **confirm embedder.embed is called (absolute rule)** |
| **B5** | Hallucination prevention — no POSTGRES_URL / model failure / exception → empty result | Inject failures → verify the fallback |
| **R1** | Write the six convention documents (paired with detectors, descriptive) | Human review |
| (unchanged) | `augment.py`, `llm_refiner`, R8 | **Only confirm green by re-running the existing tests** |

> All external dependencies (BGE-M3, pgvector, Gemini) are **mocked**. → Unit tests run immediately without a model, DB or keys.

---

## 8. Key Decisions and Cautions (Final, Reflecting the Risks — Option B)

- **Risks 1 and 2**: embedding, storage and retrieval are **performed directly by Dev3**. However, **storage = retrieval model (BGE-M3)** is enforced structurally by sharing `rag/embedder.py`. The table and dimension are concentrated in one module.
- **Risk 3**: quantitative criteria (coverage %) are **structured in config/conventions.py** (no natural-language parsing via RAG). — Complete.
- **Risk 4**: the search query is **the entire issue message**.
- **RAG's role is limited**: **qualitative content only (citing guidance in comments).** No involvement in the quantitative logic of PR verdicts.
- **Output contract unchanged**: the `search_convention()` signature and return type are unchanged → no modifications to augment, the LLM or R8.
- **Hallucination prevention**: score < 0.5 / no DB or model → empty result → standard fallback. No fabricated documents.
- **Prerequisites**: the pgvector extension in GCP. Downloading and running BGE-M3 (~2GB) on CPU.
- **⚠️ source_url before production (found in the real-measurement demo)**: if `source_url` is empty when conventions are loaded, Gemini **fabricates fake links (`docs/...`)** in the comment (the cited "text" itself is from the real internal document). Before real operation, do one of the following: (1) populate `source_url` with the **internal wiki URL** for each loaded document, or (2) add an instruction to the `llm_refiner` prompt: **"do not create links when source_url is absent"**.

---

## 9. One-Line Summary (Option B)

> **Dev3 performs embedding, storage and retrieval itself, but storage = retrieval model (BGE-M3) is enforced through a shared embedder. Quantitative criteria are structured in config (not RAG); only qualitative guidance goes through RAG (comment citations). The search query is the entire message; with score < 0.5 or no DB/model, the standard fallback applies. Because the search_convention return type is unchanged, augment, the LLM and R8 stay as they are. All tests are isolated with mocks.**

---

## 10. Kickoff Message for Claude in VS Code (Copy and Paste — Option B)

```
You are a senior architect on our team. Read RAG_설계서.md (Option B).
I am not a developer by training and cannot read the code directly. Do not write production code right away;
first present the plan according to the design document's §6 module structure + §7 TDD plan, and implement only after we agree.

Must follow (the design document's ⚠️ four major risks — Option B):
1. Storage = retrieval embedding model is identical (BGE-M3) → share embed() from the single location rag/embedder.py
2. Concentrate the convention_embeddings table and dimension (1024) in one module; CREATE EXTENSION IF NOT EXISTS vector
3. No natural-language RAG parsing of quantitative criteria (coverage %) → structured in config/conventions.py (complete)
4. The search query is the entire issue message (no short keywords)
+ The search_convention() signature and return type are unchanged → do not touch augment, llm_refiner or R8
+ All external dependencies (BGE-M3, pgvector, Gemini) are mocked for 100% isolated unit tests

TDD: tests first → pass → next. One thing at a time; if you get stuck, stop and ask.
```

---

*Related: 다음_작업_인수인계.md §3 (summary only), DEV3_PRD.md. config/conventions.py (quantitative, complete), rag/augment.py (qualitative, unchanged).*

---

<!-- Korean original below -->

# 🔍 Dev3 사내 컨벤션 RAG — 설계서 (B안·자급자족·정본)

> ⭐ **이 파일이 RAG 설계의 유일한 정본.** (인수인계 §3은 요약일 뿐, 상세는 여기)
> 이 문서 = 구현 청사진. VS Code 클로드는 이거 보고 TDD로 구현만 하면 됨.
> LLM = Gemini 2.5 Flash 통일. 임베딩 = **BGE-M3(무료, 1024차원)**. 벡터DB = **내 GCP Postgres + pgvector**.

> ### 🔄 아키텍처 변경 이력 — A안 → B안 (2026-06-03)
> 원래 설계(A안)는 **"Dev1 KMS 검색 API에 위임"** 이었음. 그런데 앞단(오케스트레이터·API)이
> 없어지면서 **B안 = "자급자족"** 으로 전환:
> - 컨벤션 문서를 **Dev3가 직접** BGE-M3로 임베딩 → **내 pgvector 테이블에 저장**.
> - 런타임에 이슈를 **Dev3가 직접** BGE-M3로 임베딩 → **pgvector가 DB 안에서 코사인 검색** → top-k.
> - **절대규칙: 저장 임베딩 모델 == 검색 임베딩 모델 (둘 다 BGE-M3).** → 공유 `embedder.py`로 구조 강제.
> - `search_convention()` **시그니처·반환형은 그대로** → `augment.py`·`llm_refiner`·R8 **안 건드림** (안쪽만 교체).
> - 위험 3·4는 **그대로 유지**, 위험 1·2만 "직접 수행 + 모델 동일 강제"로 갱신.

---

## ⚠️⚠️ 설계 검증으로 발견한 4대 위험 + 확정 해결책 (가장 중요 — 먼저 읽어라)

> 초안 설계를 리뷰하다 발견한 함정들. **이 해결책을 반드시 지킬 것.** 안 지키면 운영에서 터짐.

| # | 위험 | 왜 터지나 | ✅ 확정 해결책 (B안) |
|---|---|---|---|
| **1** | **저장·검색 모델 불일치** | 적재할 때와 검색할 때 임베딩 모델(또는 버전)이 다르면 벡터 공간이 어긋나 **검색이 통째로 엉뚱해짐** | **저장=검색 모델을 BGE-M3로 통일**하고, 임베딩 함수를 **`rag/embedder.py` 한 곳**에만 두어 적재 스크립트·retriever가 **같은 `embed()`를 공유**. 모델 교체는 한 곳만 수정 |
| **2** | **테이블 스키마 강결합** | 차원·컬럼·테이블명을 여기저기 하드코딩하면 바꿀 때 무경고로 깨짐 | **`convention_embeddings` 테이블 1곳 소유(Dev3)** + DDL/차원(`vector(1024)`)을 한 모듈에 집중. `CREATE EXTENSION IF NOT EXISTS vector`로 멱등 |
| **3** | **정량 수치 자연어 파싱 (제일 위험)** | "신규 90% 필수, 레거시 80%" 같은 문장에서 0.9 파싱? LLM/정규식 오작동 → **PR 통과/탈락 판정이 깨짐 = 재앙** | **정량 룰은 RAG로 절대 안 뽑음.** `config/conventions.py`에 **구조화**해서 박음. RAG(자연어)는 **정성(설명·가이드)에만** *(A안과 동일·유지)* |
| **4** | **짧은 키워드 벡터검색 품질** | "N+1" 2단어만 던지면 벡터검색이 엉뚱한 문서 매칭 | **이슈 message 통째로** 쿼리에. "N+1 쿼리: 루프 안에서 DB 호출이 반복됩니다" 전체를 검색어로 *(A안과 동일·유지)* |

### 이 4개가 바꾸는 핵심 원칙
```
정량 기준 (커버리지% 등)  → RAG ❌  →  config/conventions.py 구조화 ✅   (위험 3)
정성 가이드 (설명·패턴)    → RAG ✅ (코멘트 인용에만 한정)
임베딩·저장·검색          → Dev3가 직접 수행 ✅  →  단, 저장=검색 모델 동일(BGE-M3) 강제   (위험 1·2)
검색 쿼리                 → 키워드 ❌  →  이슈 message 통째로 ✅          (위험 4)
```

> **즉 RAG의 역할을 "정성 코멘트 강화"로 좁힌다.** PR 판정을 좌우하는 정량 기준은 RAG 밖(구조화 데이터)에 둔다.

---

## 0. 한 줄 정의

> 신입 PR을 평가할 때, **사내 코딩 컨벤션 문서를 검색해서** 코멘트에 "우리 팀 방식 + 사내 가이드"를 녹인다. 평가 기준(커버리지 % 등 정량)은 RAG가 아니라 `config/conventions.py`로 맞춘다. → Dev3가 "범용 도구"에서 "우리 회사 전용 리뷰어"로.

---

## 1. ⚠️ 시작 전 필요한 것 (사전 데이터) — "바로 시작" 안 되는 이유

RAG는 **검색할 문서가 있어야** 작동. 지금 그 문서가 없음. 그래서 **순서상 저장(문서 준비·적재)부터**.

### 1.1 만들어야 할 사내 컨벤션 문서 (재료) — 탐지기 6개와 짝
서술형(설명·패턴)만. **숫자(커버리지 %)는 문서에 넣어도 파싱하지 않음 — 정량은 `config/conventions.py`**(위험 3).

| 문서 | 짝이 되는 탐지기 | 들어갈 내용 (서술형 예시) |
|---|---|---|
| **커버리지 가이드** | TEST-001 | "테스트 없는 변경은 머지 금지", "결제·인증은 특히 꼼꼼히" (구체 %는 config) |
| **테스트 누락 가이드** | TEST-004 | "public 함수엔 단위 테스트 필수", 네이밍/배치 규칙 |
| **엣지케이스 가이드** | TEST-003 | "null·빈값·음수·경계값을 항상 테스트", 우리 팀 체크리스트 |
| **N+1 가이드** | PERF-002 | "루프 내 DB 호출 금지, selectinload 표준", 발견 시 대응 |
| **복잡도 가이드** | PERF-001 | "O(n²) 이상 리뷰 필수", 평탄화/자료구조 패턴 |
| **메모리 가이드** | PERF-003 | "전역 컬렉션 무한 누적 주의", 캐시 만료 패턴 |

> **MVP**: 위 문서를 짧은 markdown으로. 실제 사내 문서 없으면 공개 자료(Google Style Guide 등) + 팀 합의값으로 시작.

### 1.2 Dev3가 직접 갖춰야 할 것 (B안 — 직접 수행)
- 🔧 **BGE-M3 임베딩** — `sentence-transformers`의 `SentenceTransformer("BAAI/bge-m3")`. 약 2GB, CPU 동작(문서 소수라 OK). `rag/embedder.py` 한 곳에 집중(절대규칙).
- 🔧 **pgvector 테이블** — 내 GCP Postgres에 `convention_embeddings`(`vector(1024)`). `CREATE EXTENSION IF NOT EXISTS vector` 필요.
- 🔧 **적재 스크립트** — §1.1 문서를 청크→`embed()`→테이블 INSERT (1회·사전).
- ✅ **Gemini 2.5 Flash** — 코멘트 생성에 이미 사용 중(R8 완료).
- ✅ **`config/conventions.py`** — 정량 룰(R3·R4 완료, 위험 3).

### 1.3 결론
B안은 외부 KMS에 의존하지 않는 **자급자족 검색·활용 계층**. Dev3가 ① 문서 쓰고 ② BGE-M3로 임베딩해 내 테이블에 넣고 ③ 검색해서 ④ 코멘트에 인용까지 직접 한다. 단, **저장과 검색이 같은 모델**이어야 함(위험 1).

---

## 2. 전체 흐름 (RAG 3단계 — B안)

```mermaid
flowchart TD
    subgraph STORE["③ 저장 (1회·사전)"]
        DOC["사내 컨벤션 문서 작성<br/>(탐지기 6개와 짝)"] --> EMB1["embedder.embed()<br/>BGE-M3"]
        EMB1 --> TBL["convention_embeddings<br/>(내 GCP pgvector)"]
    end

    subgraph RETRIEVE["① 검색 (PR마다)"]
        ISSUE["탐지된 이슈"] --> QUERY["검색 쿼리<br/>(이슈 message 통째로)"]
        QUERY --> EMB2["embedder.embed()<br/>BGE-M3 (저장과 동일!)"]
        EMB2 --> SEARCH["pgvector 코사인 검색<br/>(DB 안에서, top-k)"]
        SEARCH --> DOCS["관련 문서 조각 top-k<br/>+ score(=1-거리)"]
    end

    subgraph AUGMENT["② 적용 (PR마다)"]
        DOCS --> CMT["Gemini 코멘트에 인용<br/>(augment·llm_refiner — 불변)"]
    end

    TBL -.저장된 벡터.-> SEARCH
    EMB1 -.같은 함수 공유 (절대규칙).-> EMB2
```

---

## 3. ③ 저장 (Store) 설계 — Dev3 직접 (위험 1·2 반영)

### 할 일
1. §1.1 문서 작성 (markdown).
2. **B0**: GCP Postgres에 pgvector 확장 확인/설치 (`CREATE EXTENSION IF NOT EXISTS vector`).
3. **`convention_embeddings` 테이블 생성** — `vector(1024)` 컬럼 + 메타(doc_title, source_url, content).
4. **적재 스크립트 실행** — 문서 청크 → `embedder.embed()` → INSERT.

### 테이블 (예시)
```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS convention_embeddings (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    doc_title  text NOT NULL,
    source_url text DEFAULT '',
    content    text NOT NULL,
    embedding  vector(1024) NOT NULL   -- BGE-M3
);
```
> ⚠️ 차원(1024)·모델(BGE-M3)은 **저장·검색이 반드시 동일**(위험 1). 둘 다 `rag/embedder.py` 경유.

---

## 4. ① 검색 (Retrieve) 설계 — Dev3 직접 pgvector 검색 (위험 1·2·4 반영)

### 4.1 검색 쿼리 생성 (위험 4 반영)
키워드만 ❌ → **이슈 message 통째로** 쿼리에 사용.

| 이슈 | 검색 쿼리 (message 통째로) |
|---|---|
| N+1 | "N+1 쿼리: 루프 안에서 DB 호출이 반복됩니다" |
| 커버리지 | "테스트 라인 커버리지 26.7% < 기준 80%" |

### 4.2 검색 — 쿼리 임베딩 + pgvector 코사인 (직접 수행, 모델 동일)
```python
# rag/retriever.py (B안 재작성) — 시그니처·반환형은 A안과 동일!
def search_convention(query_text: str, top_k: int = 3) -> list[dict]:
    """이슈 message 통째로(위험 4) → BGE-M3 임베딩 → pgvector 코사인 검색.

    반환: [{content, doc_title, source_url, score}, ...] (없으면 빈 리스트).
    score = 1 - 코사인거리 (높을수록 유사). RAG_SCORE_MIN 미만 제거(환각 방지).
    POSTGRES_URL 없음 / 모델 로드 실패 / 예외 → 빈 리스트 (표준 fallback).
    """
    # 1) embedder.embed([query_text]) → 1024차원 벡터  (저장과 동일 함수!)
    # 2) SELECT content,doc_title,source_url, 1-(embedding <=> %s) AS score
    #    FROM convention_embeddings ORDER BY embedding <=> %s LIMIT top_k
    # 3) score >= RAG_SCORE_MIN 만 반환
```
> ⚠️ 저장 때와 **같은 `embed()`** 사용(위험 1). pgvector `<=>` = 코사인 거리.
> 외부 의존(모델·DB)은 테스트에서 **전부 Mock**으로 고립.

### 4.3 환각 방지 (위험·정직성) — A안과 동일·유지
- 검색 결과 **score < RAG_SCORE_MIN(0.5)** → 제거("관련 사내 문서 없음").
- DB·모델·문서 없으면 → **빈 결과 → 업계 표준 fallback** (없는 문서 지어내지 않음).

---

## 5. ② 적용 (Augment) 설계 — ⭐ 변경 없음 (인터페이스 불변)

### ⓐ 평가 기준 반영 (정량) — RAG 아님, 구조화 데이터 (위험 3) — 완료(R3·R4)
`config/conventions.py`의 `COVERAGE_RULES` + `threshold_for()`. 팀이 기준 바꾸면 이 dict만 수정. **RAG 자연어 파싱 절대 금지.**

### ⓑ 코멘트에 인용 (정성) — 완료(R7·R8), B안에서 그대로
- `rag/augment.py`의 `format_context()`·`augment_issues()` → `Issue.rag_context` 채움.
- `pr-comment-agent/llm_refiner.py`가 `rag_context`를 프롬프트에 인용.
- **B안은 retriever 속만 바꾸므로 이 계층은 한 줄도 안 바뀜** (반환형 동일 보장).

---

## 6. 모듈 구조 (B안)

```
test-performance-agent/
├── config/conventions.py     # ✅ 완료 — 정량 룰 (구조화, 위험 3)
└── rag/
    ├── embedder.py           # 🆕 BGE-M3 embed() — 저장·검색 공유(절대규칙·위험 1)
    ├── load_conventions.py   # 🆕 문서 → embed → convention_embeddings INSERT (1회)
    ├── retriever.py          # 🔄 재작성 — 쿼리 embed + pgvector 코사인 검색
    └── augment.py            # ✅ 불변 — 검색결과 → rag_context 포맷 (정성만)
```

### 미들웨어 역할 (불변)
```
탐지기 → DTO(Issue) → [RAG 미들웨어] retriever(검색) → augment(rag_context 채움) → llm_refiner(코멘트 인용)
```
- 출력 계약(AgentOutput) **불변**. Issue.rag_context(선택 필드) 그대로.

---

## 7. 구현 순서 (TDD) — 100% 고립 테스트 (모델·DB 없이)

> 실제 모델/DB 없이 단위 테스트 가능하게 — BGE-M3·psycopg2 전부 Mock.

| Task | 내용 | 고립 테스트 (Mock) |
|---|---|---|
| **B0** | pgvector 확장 존재 확인 (DDL에 `CREATE EXTENSION IF NOT EXISTS vector`) | — (협의/확인) |
| **B1** | `rag/embedder.py` — BGE-M3 `embed(texts)->list[vector]` (공유·단일 출처) | 모델 mock → 인터페이스·1024차원·배치 검증 |
| **B2** | `convention_embeddings` DDL + ensure 함수 (persist의 `ensure_*` 패턴) | conn mock → 확장+테이블 DDL 실행 검증 |
| **B3** | `rag/load_conventions.py` — 문서→`embed()`→INSERT | embed·conn mock → 청크 N개 INSERT 검증, **embedder.embed 호출 확인(절대규칙)** |
| **B4** | `rag/retriever.py` 재작성 — 쿼리 embed→pgvector 코사인→{content,...,score} | embed·conn mock → 반환형·정렬·top_k·**embedder.embed 호출 확인(절대규칙)** |
| **B5** | 환각 방지 — POSTGRES_URL 없음/모델 실패/예외 → 빈 결과 | 실패 주입 → fallback 검증 |
| **R1** | 컨벤션 문서 6개 작성 (탐지기와 짝, 서술형) | 사람 검토 |
| (불변) | `augment.py`·`llm_refiner`·R8 | **기존 테스트 재실행으로 green 확인만** |

> 모든 외부 의존(BGE-M3·pgvector·Gemini)은 **Mock**으로. → 모델/DB/키 없이 즉시 단위테스트.

---

## 8. 핵심 결정·주의 (위험 반영 최종 — B안)

- **위험 1·2**: 임베딩·저장·검색은 **Dev3 직접**. 단 **저장=검색 모델(BGE-M3) 동일**을 `rag/embedder.py` 공유로 구조 강제. 테이블·차원은 한 모듈에 집중.
- **위험 3**: 정량 기준(커버리지%)은 **config/conventions.py 구조화** (RAG 자연어 파싱 금지). — 완료.
- **위험 4**: 검색 쿼리는 **이슈 message 통째로**.
- **RAG 역할 한정**: **정성(코멘트 가이드 인용)에만.** PR 판정 정량 로직엔 관여 X.
- **출력 계약 불변**: `search_convention()` 시그니처·반환형 불변 → augment·LLM·R8 무수정.
- **환각 방지**: score<0.5 / DB·모델 없음 → 빈 결과 → 표준 fallback. 문서 지어내지 않음.
- **전제조건**: GCP에 pgvector 확장. CPU에서 BGE-M3(~2GB) 다운로드·구동.
- **⚠️ 운영 전 source_url (실측 데모에서 발견)**: 컨벤션 적재 시 `source_url`이 빈 값이면, Gemini가 코멘트에 **가짜 링크(`docs/...`)를 지어냄** (인용 "텍스트"는 진짜 사내문서). 실운영 전 둘 중 하나: ① 적재 문서마다 사내 위키 **URL을 `source_url`에 채움**, 또는 ② `llm_refiner` 프롬프트에 **"source_url 없으면 링크를 만들지 말 것"** 지시 추가.

---

## 9. 한 줄 요약 (B안)

> **임베딩·저장·검색을 Dev3가 직접 하되, 저장=검색 모델(BGE-M3)을 공유 embedder로 강제. 정량 기준은 config 구조화(RAG 아님), 정성 가이드만 RAG로(코멘트 인용). 검색 쿼리는 message 통째로, score<0.5나 DB·모델 없으면 표준 fallback. search_convention 반환형 불변이라 augment·LLM·R8은 그대로. 전부 Mock 고립 테스트.**

---

## 10. VS Code 클로드에게 줄 시작 메시지 (복붙 — B안)

```
너는 우리 팀 시니어 아키텍트다. RAG_설계서.md(B안) 읽어라.
나는 비전공자라 코드 직접 못 본다. 바로 프로덕션 코드 짜지 말고,
설계서 §6 모듈구조 + §7 TDD플랜대로 먼저 제시하고 합의 후 구현하라.

반드시 지킬 것 (설계서 ⚠️ 4대 위험 — B안):
1. 저장=검색 임베딩 모델 동일(BGE-M3) → rag/embedder.py 한 곳의 embed() 공유
2. convention_embeddings 테이블·차원(1024)은 한 모듈에 집중, CREATE EXTENSION IF NOT EXISTS vector
3. 정량 기준(커버리지%)은 RAG 자연어 파싱 금지 → config/conventions.py 구조화(완료)
4. 검색 쿼리는 이슈 message 통째로 (짧은 키워드 X)
+ search_convention() 시그니처·반환형 불변 → augment·llm_refiner·R8 안 건드림
+ 모든 외부의존(BGE-M3·pgvector·Gemini)은 Mock으로 100% 고립 단위테스트

TDD: 테스트 먼저 → 통과 → 다음. 한 번에 하나씩, 막히면 멈추고 물어봐라.
```

---

*연계: 다음_작업_인수인계.md §3(요약만), DEV3_PRD.md. config/conventions.py(정량·완료), rag/augment.py(정성·불변).*
