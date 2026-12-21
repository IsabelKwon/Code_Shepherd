# Integration E2E Report — dev3 code_review_agent → Team m3

**Branch**: `feat/m3-dev3-integration`  
**Date**: 2026-06-13  
**Author**: kskt1234-netizen + Claude Sonnet 4.6

---

## 1. Integration Overview

Replaced the `m3` slot of the team stack with the dev3 team's `code_review_agent` (6-node LangGraph RAG pipeline) as a drop-in.  
Port 8004 and the `M3ReviewRequest/Response` contract were kept as-is, with no changes to the team `docker-compose.yml`.

---

## 2. Task 3 — Results of Verifying m3 Alone

| Item | Result |
|------|------|
| `GET /health` | ✅ `{"status":"ok","adapter":"dev3"}` |
| Reindex (corpus 40 chunks, bge-m3 1024d) | ✅ ChromaDB OK |
| Smoke (scene1 diff → POST /review) | ✅ 2 findings, trace of 6 nodes |
| `make eval` (12/12 golden set) | ✅ 12/12 pass |

---

## 3. Task 4 — Full Stack E2E Results

### 3.1 Infrastructure

- **Running stack**: old Code-Shepherd stack (m0/m1/m2/m4/m5/api-core/frontend/neo4j)
- **Our m3**: `code-shepherd-new-m3-1` (port 8004)
- **Network bridge**: `docker network connect --alias m3 code-shepherd_code-shepherd code-shepherd-new-m3-1`

### 3.2 Pipeline Chain (trace_id: b08e860e-232c-4696-8ba2-f03b846e8620)

```
m1 /triggers/pr (HMAC 202)
  → m2 /analyze/static       200  45ms
  → m2 /analyze/security     200  61ms
  → m3 /verify/tests         200  94ms  ← stub (empty pass)
  → m3 /analyze/performance  200  97ms  ← stub (empty pass)
  → m3 /review               200 4094ms ← dev3 RAG pipeline
verdict: rework | comment_posted: true
```

### 3.3 RAG Pipeline Trace (⓪→⑤)

| Node | Result |
|------|------|
| ⓪ assemble_input | pr_context 1211 chars |
| ① extract_concepts | 5 concepts, 8 instructions |
| ② retrieve (KMS) | 8 chunks (CONV-API-001, CONV-DB-004, CONV-ERR-006, CONV-SQL-008) |
| ③ check_sufficiency | route=proceed |
| ④ judge | 2 findings (2 violations) |
| ⑤ compose_comment | comment 1269 chars |

### 3.4 findings (CONV-DB-004, CONV-SQL-008)

| rule_id | severity | file | Reason |
|---------|----------|------|------|
| CONV-DB-004 | Major | src/payment.py | N+1 query — DB call inside a loop |
| CONV-SQL-008 | Major | src/payment.py | Risk of building SQL with an f-string |

### 3.5 GitHub PR Comment

- PR: `kskt1234-netizen/-dev3-demo#4`
- Comment URL: `https://github.com/kskt1234-netizen/-dev3-demo/pull/4#issuecomment-4641726188`
- Status: ✅ posted

### 3.6 DB Load (Cloud SQL — `review_issue` Table)

| keyword | sub_category | severity | code_snippet | name_of_function |
|---------|-------------|----------|--------------|------------------|
| 동기 HTTP 호출 (sync HTTP call) | Async Sync HTTP Call - Event Loop Blocking | medium | requests.get(...) | verify_payment |
| 동기 HTTP 호출 (sync HTTP call) | Async Sync HTTP Call - Event Loop Blocking | medium | requests.post(...) | refund |
| N+1 쿼리 (N+1 query) | N+1 Query - Database Loop Call | medium | for oid in order_ids: ... | — |
| SQL 인젝션 위험 (SQL injection risk) | SQL Injection Risk - Unsafe Query Construction | medium | db.query(f"...") | — |

Confirmed that `ENABLE_DB_WRITE=false` was restored ✅

---

## 4. Issues Found and How They Were Solved

| Issue | Cause | Solution |
|------|------|------|
| Wrong COPY paths in the Dockerfile | context=`./backend` but the dev3 paths were used as-is | Added the `m3/` prefix to every COPY |
| Volume mount overwrote `.venv` | `./backend/m3:/app/service` removed the built `.venv` | Override volumes: mount only `.chroma`/`.cache`/`corpus` in addition |
| HMAC secret mismatch | Our `.env` (49 chars) and the m1 container (64 chars) had different secrets | Used `_send_test_webhook.py` inside m1 (it has the correct secret hardcoded) |
| No m1→m3 network connection | The Docker networks belonged to different stacks | `docker network connect --alias m3 code-shepherd_code-shepherd code-shepherd-new-m3-1` |
| `/verify/tests`, `/analyze/performance` 404 | dev3 m3 did not have these endpoints | Added stub endpoints compatible with the team contract |
| Wrong argument order for `insert_review_issues` | `(findings, owner, repo, pr_number)` → wrong types | Changed to `(findings, pr_number, repository)` |

---

## 5. Remaining Risks

| Item | Details | Priority |
|------|------|---------|
| Network must be reconnected | `docker compose down m3` recreates the network → `docker network connect` is needed every time | Medium |
| api-core ingest not connected | Demo repo not registered → proceeds without the m1 `pr_trigger_skipped` log (must be registered in the real flow) | Low |
| Frontend rendering not checked | The `GET /review` API response was verified, but UI rendering must be checked in a browser | Low |
| eval depends on the cache | The current 12/12 eval is based on cache hits — rerunning after clearing the cache costs LLM calls | Info |

---

## 6. Final Commit List

| Commit | Description |
|------|------|
| 38580575 | docs: 3 corrections + added the maintenance protocol |
| 845065a5 | feat(m3): ported the dev3 code_review_agent (Task 2) |
| 14fc6c77 | feat(m3): added /verify/tests, /analyze/performance stubs |
| e25787de | feat(m3): connected insert_review_issues to the /review endpoint |
