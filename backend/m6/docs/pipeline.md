# pipeline.md — Guidelines for the Automated Knowledge Graph Construction Pipeline

> Source: `backend/app/worker/tasks.py`, `interfaces/api/{pipeline,staging,prescan}.py`. An asynchronous Celery + Redis chain.

## 4.1 Five-Stage Lifecycle

### 1) Prescan (Preliminary Discovery and Duplicate Check)
- URL pattern → matched against `framework_metadata` (DB-driven regular expressions) + inference from HTML metadata → `framework/lang/version/infer_confidence`.
- Duplicate check by ETag/`content_hash (CHAR8)`. New or undetected domain → **DOMAIN_PENDING HITL interlock**.
- Output: a `knowledge_documents` record (`state=PENDING`).

### 2) Crawling (Raw Collection and Normalization)
- `crawl_task` → `state=CRAWLING`. DOM cleanup, text extraction and smart chunking → chained to `extract_task.delay()`.

### 3) Extract (AI Extraction + Multidimensional Embeddings)
- `extract_task` → `EXTRACTING`.
- **LLM**: `USE_REAL_LLM=true` → `GeminiClient` (`gemini-2.5-flash`); `false` (default) → `MockClient` (`llm_response.json`).
  - Real mode: `client.extract_concepts(chunk, doc_id, metadata)` is called sequentially per chunk, with a **4-second sleep** between chunks (free-tier limit of 20 requests/minute).
  - Mock mode: **called only once** (`chunks[0]`) regardless of the number of chunks — prevents duplicate loading of the same concept.
  - `metadata = {framework, lang, allowed_domains}` — built from `knowledge_documents.framework/lang` + a lookup of `domain_registry` (`get_registered_domains`).
- **Embeddings**: `create_embedding_client()` returns a `BgeEmbeddingClient (BAAI/bge-m3, 1024-dim)` singleton for both mock and production (loaded once per process). The former `MockEmbeddingService` (BoW) and `GeminiEmbeddingService` (text-embedding-004) remain in the code but are no longer selected — consistent with `vector(1024)` in schema.md.
- Four concept types + `domains[]` extracted as JSON → loaded as DRAFT via `write_staging_draft()` → `EXTRACTED`.
- `compute_resolve_score()` is precomputed per concept → `infer_action/infer_confidence` stored (★ component scores are 0.0; see schema.md).

### 4) HITL (Human-in-the-Loop Staging and Validation)
- Virtual node preview (`GET /api/staging/{session_id}` + `/api/graph/topology`, merged and rendered on the client).
- `approve` (DRAFT→APPROVED, `SELECT FOR UPDATE SKIP LOCKED`) / `reject` / individual `PATCH nodes/{id}`.

### 5) Write Graph & Resolve (Hybrid Persistence and Relationship Merging)
- `write_graph_task` → iterate over APPROVED → `writer.write_with_precomputed()` → Resolver branch (MERGE/RELATED_TO/NEW) → `COMMITTED`.
- Returned summary: `{"MERGE":n,"RELATED_TO":n,"NEW":n}`.

## SSE Event Types (Single Channel `/api/pipeline/stream/{session_id}`)

```json
{"type":"connected"} {"type":"log","message":"...","ts":"..."}
{"type":"step_update","agent":"Extractor","status":"SUCCESS"}
{"type":"heartbeat"} {"type":"finished"}
```
- Header `X-Accel-Buffering: no` (bypasses proxy buffering).

## ★ Bug Prevention and Improvement Requirements (Pipeline Deadlocks)

- ★ **Lock contention**: concurrent approvals/commits from multiple workers are handled without blocking via `SKIP LOCKED` — avoid a global `FOR UPDATE`.
- ★ **Deadlock prevention**: fix the write order as PG (staging) → Neo4j. Keep the same order in transactions that span both DBs.
- ★ **Re-entry after FAILED**: on failures such as `503/UNAVAILABLE` (LLM), set `state=FAILED` + clean up the session's `staging/logs`, then `/resume` or reset to PENDING (no partial nodes may remain).
- ★ **Chain idempotency**: on task retries, natural-key `MERGE` guarantees that no duplicate nodes are created.

---

<!-- Korean original below -->

# pipeline.md — 자동 지식그래프 구축 파이프라인 지침

> 출처: `backend/app/worker/tasks.py`, `interfaces/api/{pipeline,staging,prescan}.py`. Celery+Redis 비동기 체인.

## 4.1 5단계 라이프사이클

### 1) Prescan (사전 탐색 및 중복 검증)
- URL 패턴 → `framework_metadata`(DB 주도 정규식) 매칭 + HTML 메타 추론 → `framework/lang/version/infer_confidence`.
- ETag/`content_hash(CHAR8)` 중복 검증. 신규/미탐지 도메인 → **DOMAIN_PENDING HITL 인터락**.
- 산출: `knowledge_documents` 레코드(`state=PENDING`).

### 2) Crawling (원시 수집·정규화)
- `crawl_task` → `state=CRAWLING`. DOM 정제·텍스트 추출·스마트 청킹 → `extract_task.delay()` 체인.

### 3) Extract (AI 추출 + 다차원 임베딩)
- `extract_task` → `EXTRACTING`.
- **LLM**: `USE_REAL_LLM=true` → `GeminiClient`(`gemini-2.5-flash`), `false`(기본) → `MockClient`(`llm_response.json`).
  - Real 모드: 청크별 `client.extract_concepts(chunk, doc_id, metadata)` 순차 호출, 청크 간 **4초 sleep**(무료 티어 20req/min 제한).
  - Mock 모드: 청크 수와 무관하게 **1회만 호출**(`chunks[0]`) — 동일 컨셉 중복 적재 방지.
  - `metadata = {framework, lang, allowed_domains}` — `knowledge_documents.framework/lang` + `domain_registry`(`get_registered_domains`) 조회로 구성.
- **임베딩**: `create_embedding_client()`는 mock/production 공통으로 `BgeEmbeddingClient(BAAI/bge-m3, 1024-dim)` 싱글톤 반환(프로세스당 1회 로드). 구 `MockEmbeddingService`(BoW)/`GeminiEmbeddingService`(text-embedding-004)는 코드에 보존만 되고 더는 분기되지 않음 — schema.md의 `vector(1024)`와 일치.
- 4종 컨셉 + `domains[]` JSON 추출 → `write_staging_draft()`로 DRAFT 적재 → `EXTRACTED`.
- 컨셉별 `compute_resolve_score()` 사전 산출 → `infer_action/infer_confidence` 저장(★ 컴포넌트 점수는 0.0, schema.md 참조).

### 4) HITL (Human-in-the-Loop 스테이징·검증)
- 가상 노드 미리보기(`GET /api/staging/{session_id}` + `/api/graph/topology` 클라 병합 렌더).
- `approve`(DRAFT→APPROVED, `SELECT FOR UPDATE SKIP LOCKED`) / `reject` / 개별 `PATCH nodes/{id}`.

### 5) Write Graph & Resolve (하이브리드 영속화·관계 병합)
- `write_graph_task` → APPROVED 순회 → `writer.write_with_precomputed()` → Resolver 분기(MERGE/RELATED_TO/NEW) → `COMMITTED`.
- 반환 요약: `{"MERGE":n,"RELATED_TO":n,"NEW":n}`.

## SSE 이벤트 타입 (단일 채널 `/api/pipeline/stream/{session_id}`)

```json
{"type":"connected"} {"type":"log","message":"...","ts":"..."}
{"type":"step_update","agent":"Extractor","status":"SUCCESS"}
{"type":"heartbeat"} {"type":"finished"}
```
- 헤더 `X-Accel-Buffering: no`(프록시 버퍼링 우회).

## ★ 버그 방지 및 개선 요건 (Pipeline 데드락)

- ★ **락 경합**: 다중 워커 동시 승인/커밋은 `SKIP LOCKED`로 비차단 처리 — 전역 `FOR UPDATE` 회피.
- ★ **데드락 방지**: PG(staging)→Neo4j 쓰기 순서 고정. 두 DB 교차 트랜잭션 시 동일 순서 유지.
- ★ **FAILED 재진입**: `503/UNAVAILABLE`(LLM) 등 실패 시 `state=FAILED` + 세션 `staging/logs` 클린업 후 `/resume` 또는 PENDING 리셋(부분 노드 잔존 금지).
- ★ **체인 멱등성**: 태스크 재시도 시 `MERGE` 자연키로 중복 노드 미생성 보장.
