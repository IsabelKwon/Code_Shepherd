# 📦 Handoff — Three scan_issues keyword Columns (Apply After Dev2/Team Agreement)

> Implementation of handoff §3.5. **Code on the Dev3 side is complete** (model, detectors, local DB; tests pass).
> The shared GCP DB changes below must be applied **"all at once" after team agreement, to prevent production incidents**.
> (If only the gateway INSERT were changed first, saving PR analyses would fail entirely because the GCP table lacks the columns.)

---

## 0. What and Why

Normalize issues **into three fields** so that Dev4 can compute statistics easily:

| Column | Meaning | Example |
|---|---|---|
| `keyword` | Top-level category (a fixed Korean label → statistics key for `GROUP BY keyword`) | `N+1 쿼리` (N+1 query) |
| `sub_keyword` | Specific target (where / what) | `load_cart_items`, `src/cart.py:8` |
| `metric_value` | Numeric value (only when available; otherwise an empty string) | `26.7%` |

> The `keyword` values are fixed Korean labels stored in the DB and used as grouping keys, so they are kept in Korean below, with English glosses in parentheses.

---

## 1. ✅ Already Complete (Owned by Dev3, Applied)

- Added `keyword` / `sub_keyword` / `metric_value` to the `Issue` model in `contracts.py` (default empty string → 100% compatible with existing calls).
- The six detectors populate them according to the §3.5 table (below).
- Local demo DB (`persist.py` SQLite) schema and INSERT updated + round-trip test passes.
- Tests: `tests/test_keyword_columns.py` (8) + all 139 PASS.

### Values Populated per Detector (Actual Implemented Values)

| rule_id | keyword | sub_keyword | metric_value |
|---|---|---|---|
| TEST-001 (coverage) | `커버리지 미충족` (coverage not met) | `(전체)` ("(all)") | Line %, e.g., `20.0%` |
| TEST-004 (missing tests) | `테스트 누락` (missing tests) | Function name | (empty) |
| TEST-003 (edge cases)\* | `엣지케이스 누락` (missing edge cases) | Function name | (empty) |
| PERF-002 (N+1) | `N+1 쿼리` (N+1 query) | `file:line`, e.g., `src/cart.py:8` | (empty; future A2 query count) |
| PERF-001 (complexity) | `시간복잡도` (time complexity) | `O(n^2)`, etc. | (empty) |
| PERF-003 (memory)\* | `메모리 누수` (memory leak) | `file:line` | (empty) |

> \* TEST-003 and PERF-003 are not wired into `main.run()` (to protect the eval golden labels, TECH_SPEC §6) — the columns are populated and will flow through as is when connected later.
> ⚠️ PERF-001 `sub_keyword` contains only `O(n^2)`. Of "O(n^2) + function name" in §3.5, **the function name is not currently tracked by the detector** (detection is based on the top-level loop). Including the function name requires separate work → split out as a future task.

---

## 2. ✅ Applied (2026-06-03) — Shared GCP DB

> ✅ **Applied on 2026-06-03**: ran and committed the ALTER (ADD COLUMN IF NOT EXISTS, DEFAULT '') adding five columns
> (keyword, sub_keyword, metric_value, sub_category, code_context) to scan_issues. The dev3_adapter.py and gateway.py INSERTs
> also reflect the five columns. Rollback verification of the live 13-column INSERT passed. (Below is the record of the procedure used at the time.)

### (A) GCP Postgres — Add scan_issues Columns
```sql
ALTER TABLE scan_issues
  ADD COLUMN IF NOT EXISTS keyword      text DEFAULT '',
  ADD COLUMN IF NOT EXISTS sub_keyword  text DEFAULT '',
  ADD COLUMN IF NOT EXISTS metric_value text DEFAULT '';
```

### (B) `webhook-gateway/agents/dev3_adapter.py` — Add Three Keys to the Dict
In `analyze()`'s issues.append({...}):
```python
issues.append({
    "severity": i.severity, "file": i.file, "line": i.line,
    "message": i.message, "rule_id": i.rule_id,
    "suggestion": i.suggestion, "_agent": o.agent,
    "keyword": i.keyword, "sub_keyword": i.sub_keyword,   # ← added
    "metric_value": i.metric_value,                       # ← added
})
```

### (C) `webhook-gateway/gateway.py` `_persist_to_db` — Three Columns in the scan_issues INSERT
```python
cur.execute("""
    INSERT INTO scan_issues
      (scan_id, agent, severity, rule_id, file, line, message, suggestion,
       keyword, sub_keyword, metric_value)
    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
""", (scan_id, ag, i["severity"], i.get("rule_id", ""),
      i.get("file", ""), i.get("line"), i.get("message", ""),
      i.get("suggestion", ""),
      i.get("keyword", ""), i.get("sub_keyword", ""), i.get("metric_value", "")))
```

> **Application order**: (A) ALTER first → then deploy the (B)(C) code. Violating this order causes production INSERTs to fail.

---

## 2.5 Additional Columns — sub_category / code_context (Dev4's Second Request, Applied Together with the Above)

Code on the Dev3 side is complete (model, detectors, local SQLite, tests). The GCP change is handled **bundled into the same PR** as the three keyword fields above.

| Column | Meaning | Populated by |
|---|---|---|
| `sub_category` | Standard sub-type label (fixed mapping for detected items only) | PERF-001=`Nested Loop`, PERF-002=`Database/API Loop Call`, TEST-003=`null·빈값 미처리` (null/empty values not handled), TEST-001=`라인·브랜치` (line/branch). PERF-003 and TEST-004 are empty (not in Yejin's list; backlog) |
| `code_context` | One-line description of the function (LLM = Gemini) | `enrich/code_context.py` sends the issue's function source → LLM. **Empty (disabled) without GOOGLE_API_KEY**. Empty for issues without a line (overall coverage) |

### (A) GCP Postgres — Add Columns (Merge into the keyword ALTER Above)
```sql
ALTER TABLE scan_issues
  ADD COLUMN IF NOT EXISTS sub_category text DEFAULT '',
  ADD COLUMN IF NOT EXISTS code_context text DEFAULT '';
```
### (B) Add `"sub_category": i.sub_category, "code_context": i.code_context` to issues.append({...}) in `dev3_adapter.py`
### (C) Add the two columns/placeholders to the scan_issues INSERT in `gateway.py` `_persist_to_db`

> ⚠️ `persist_pg()` in `persist.py` (the GCP path) **does not yet INSERT** keyword, sub_category or code_context (only the local SQLite `persist()` populates them). When applying the GCP change, `persist_pg` must be updated as well.
> 💸 When code_context is enabled (GOOGLE_API_KEY present), every PR analysis makes a Gemini call per function → cost and latency. The same function is called only once (cached), but if this is not wanted, leaving the key empty disables it automatically.

---

## 3. Message to Share with Dev4 (Proposed)

> "Instead of the two fields you requested, we normalized issues into **three fields** (`keyword` top-level category / `sub_keyword` detail / `metric_value` numeric value).
>  You can compute statistics directly with `GROUP BY keyword` (e.g., 'N+1 query, 8 times this month'), and use `metric_value`
>  for numbers on their own (e.g., 26.7% → growth chart). The table above shows the values each detector populates."

---

<!-- Korean original below -->

# 📦 핸드오프 — scan_issues keyword 3컬럼 (Dev2/팀 합의 후 적용)

> 인수인계 §3.5 구현. **Dev3 쪽 코드는 완료**(모델·탐지기·로컬 DB, 테스트 통과).
> 아래 GCP 공유 DB 변경은 **운영 장애를 막기 위해 팀 합의 후 "한 번에" 적용**해야 함.
> (지금 게이트웨이 INSERT만 먼저 바꾸면, GCP 표에 컬럼이 없어 PR 분석 저장이 통째로 실패함.)

---

## 0. 무엇을 / 왜

이슈를 Dev4가 통계 내기 쉽게 **3칸으로 정규화**:

| 컬럼 | 의미 | 예시 |
|---|---|---|
| `keyword` | 대분류 (고정 한글 라벨 → `GROUP BY keyword` 통계 키) | `N+1 쿼리` |
| `sub_keyword` | 세부 대상 (어디서/무엇이) | `load_cart_items`, `src/cart.py:8` |
| `metric_value` | 수치 (있을 때만, 없으면 빈 문자열) | `26.7%` |

---

## 1. ✅ 이미 완료 (Dev3 소유, 적용됨)

- `contracts.py` `Issue` 모델에 `keyword`/`sub_keyword`/`metric_value` 추가 (기본 빈 문자열 → 기존 호출 100% 호환).
- 탐지기 6개가 §3.5 표대로 채움 (아래 표).
- 로컬 데모 DB(`persist.py` SQLite) 스키마·INSERT 반영 + 라운드트립 테스트 통과.
- 테스트: `tests/test_keyword_columns.py` (8건) + 전체 139건 PASS.

### 탐지기별 채우는 값 (실제 구현값)

| rule_id | keyword | sub_keyword | metric_value |
|---|---|---|---|
| TEST-001 (커버리지) | `커버리지 미충족` | `(전체)` | 라인% 예: `20.0%` |
| TEST-004 (테스트 누락) | `테스트 누락` | 함수명 | (빈값) |
| TEST-003 (엣지케이스)\* | `엣지케이스 누락` | 함수명 | (빈값) |
| PERF-002 (N+1) | `N+1 쿼리` | `파일:줄` 예: `src/cart.py:8` | (빈값, 향후 A2 쿼리횟수) |
| PERF-001 (복잡도) | `시간복잡도` | `O(n^2)` 등 | (빈값) |
| PERF-003 (메모리)\* | `메모리 누수` | `파일:줄` | (빈값) |

> \* TEST-003·PERF-003은 `main.run()`에 미연결(eval 골든 라벨 보호, TECH_SPEC §6) — 컬럼은 채워두었고, 추후 연결 시 그대로 흐름.
> ⚠️ PERF-001 `sub_keyword`는 `O(n^2)`만 넣음. §3.5의 "O(n^2) + 함수명"에서 **함수명은 현재 탐지기가 추적 안 함**(최상위 루프 기준 탐지). 함수명까지 넣으려면 별도 작업 필요 → 향후 과제로 분리.

---

## 2. ✅ 적용 완료 (2026-06-03) — GCP 공유 DB

> ✅ **2026-06-03 적용됨**: scan_issues에 5컬럼(keyword·sub_keyword·metric_value·sub_category·code_context)
> ALTER(ADD COLUMN IF NOT EXISTS, DEFAULT '') 실행·커밋 완료. dev3_adapter.py·gateway.py INSERT도
> 5컬럼 반영. 라이브 13컬럼 INSERT 롤백 검증 통과. (아래는 적용 당시 절차 기록)

### (A) GCP Postgres — scan_issues 컬럼 추가
```sql
ALTER TABLE scan_issues
  ADD COLUMN IF NOT EXISTS keyword      text DEFAULT '',
  ADD COLUMN IF NOT EXISTS sub_keyword  text DEFAULT '',
  ADD COLUMN IF NOT EXISTS metric_value text DEFAULT '';
```

### (B) `webhook-gateway/agents/dev3_adapter.py` — dict에 3키 추가
`analyze()`의 issues.append({...}) 에:
```python
issues.append({
    "severity": i.severity, "file": i.file, "line": i.line,
    "message": i.message, "rule_id": i.rule_id,
    "suggestion": i.suggestion, "_agent": o.agent,
    "keyword": i.keyword, "sub_keyword": i.sub_keyword,   # ← 추가
    "metric_value": i.metric_value,                       # ← 추가
})
```

### (C) `webhook-gateway/gateway.py` `_persist_to_db` — scan_issues INSERT에 3컬럼
```python
cur.execute("""
    INSERT INTO scan_issues
      (scan_id, agent, severity, rule_id, file, line, message, suggestion,
       keyword, sub_keyword, metric_value)
    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
""", (scan_id, ag, i["severity"], i.get("rule_id", ""),
      i.get("file", ""), i.get("line"), i.get("message", ""),
      i.get("suggestion", ""),
      i.get("keyword", ""), i.get("sub_keyword", ""), i.get("metric_value", "")))
```

> **적용 순서**: (A) ALTER 먼저 → 그 다음 (B)(C) 코드 배포. 순서 어기면 운영 INSERT 실패.

---

## 2.5 추가 컬럼 — sub_category / code_context (Dev4 2차 요청, 위와 함께 적용)

Dev3 쪽 코드는 완료(모델·탐지기·로컬 SQLite·테스트). GCP 적용은 위 keyword 3칸과 **같은 PR로 묶어** 처리.

| 컬럼 | 의미 | 채우는 곳 |
|---|---|---|
| `sub_category` | 표준 세부 유형 라벨 (탐지 항목만 고정 매핑) | PERF-001=`Nested Loop`, PERF-002=`Database/API Loop Call`, TEST-003=`null·빈값 미처리`, TEST-001=`라인·브랜치`. PERF-003·TEST-004는 빈 값(예진님 목록 외, 백로그) |
| `code_context` | 함수 한 줄 설명 (LLM=Gemini) | `enrich/code_context.py`가 이슈의 함수 소스→LLM. **GOOGLE_API_KEY 없으면 빈 값(비활성)**. 라인 없는 이슈(커버리지 전체)는 빈 값 |

### (A) GCP Postgres — 컬럼 추가 (위 keyword ALTER에 합치기)
```sql
ALTER TABLE scan_issues
  ADD COLUMN IF NOT EXISTS sub_category text DEFAULT '',
  ADD COLUMN IF NOT EXISTS code_context text DEFAULT '';
```
### (B) `dev3_adapter.py` issues.append({...})에 `"sub_category": i.sub_category, "code_context": i.code_context` 추가
### (C) `gateway.py` `_persist_to_db` scan_issues INSERT 컬럼/플레이스홀더에 2개 추가

> ⚠️ `persist.py`의 `persist_pg()`(GCP 경로)는 현재 keyword·sub_category·code_context를 **아직 INSERT하지 않음**(로컬 SQLite `persist()`만 채움). GCP 적용 시 `persist_pg`도 함께 갱신 필요.
> 💸 code_context는 켜지면(GOOGLE_API_KEY 존재) PR 분석마다 함수별 Gemini 호출 → 비용·지연 발생. 같은 함수는 1회만 호출(캐시)하지만, 원치 않으면 키를 비우면 자동 비활성.

---

## 3. Dev4에게 공유할 메시지 (제안)

> "이슈를 요청하신 2칸 대신 **3칸**(`keyword` 대분류 / `sub_keyword` 세부 / `metric_value` 수치)으로
>  정규화했습니다. `GROUP BY keyword`로 바로 통계(예: 'N+1 쿼리 이번 달 8회'), `metric_value`로
>  수치만 따로(예: 26.7% → 성장그래프) 쓰실 수 있습니다. 위 표가 탐지기별 채우는 값입니다."
