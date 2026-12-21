# ROADMAP.md — Planned Work (v2+)

> Bugs and remaining items to address now are tracked in ISSUES.md. This document covers only "features to add or improve later."
> Each item starts with its background, so that the rationale remains clear when revisited later.

---

## v1 Completion Status (Baseline)

- Webhook → m1 → m2 → m3 (dev3 RAG) → GitHub comment → DB load → trace shown in the frontend
- Six-node LangGraph pipeline (claude-sonnet-4-6 + bge-m3 + ChromaDB)
- 8 corpus rules, 12 golden set PRs, eval 12/12 (100% detection rate, 0 false positives, 0 hallucinations, 100% gap accuracy)
- Integrated into the team stack (single docker compose, m3 slot replaced)

---

## 🌟 v2-1. Real-Time Trace Display (Top Priority — Demo Impact)

### Why It Is Needed (Background)
The frontend currently uses **polling**. When a PR is opened → the backend analyzes it (tens of seconds) → only once it finishes are the results fetched in one batch. As a result, a user who opens a PR and returns to the website **sees an empty screen until the analysis completes**, with no indication that the analysis is even running.

The trace timeline (⓪→⑤, with the time taken at each step) is already included in the result and rendered in the frontend — but it appears **all at once, after completion**. (For reference: the `RAG pipeline execution flow` toggle shows ⓪ input collection → ① concept extraction → ② KMS search → ③ sufficiency judgment → ④ rule verdict → ⑤ comment generation, each with its time in ms.)

### Goal (What to Build)
From the moment the user opens a PR and returns to the website, **the steps of the analysis fill in one by one in real time**:
```
PR created
  ↓ (real time)
⓪ Input collection ✓ (421 characters)
① Concept extraction ✓ (36ms, 4 concepts)
② KMS search ... ← in progress (spinner)
③ Sufficiency judgment (waiting)
④ Rule verdict (waiting)
⑤ Comment generation (waiting)
```
This is shown in an expandable toggle, so that while waiting the user can see in real time "which step is running now and how long each step took."

### Phased Implementation Path
- **Phase A (half a day, first)**: show a loading state
  - While the frontend polls GET /review and receives `found: false`, show "Analyzing..." + a spinner
  - When `found: true`, switch to the completed trace timeline
  - The step progress is not yet real time — but it is visible that "the analysis is running"
- **Phase B (1–2 days, true real time)**: SSE (Server-Sent Events)
  - m3 pushes an event to the frontend each time a node finishes
  - The frontend receives it and fills in the timeline one step at a time
  - Endpoint: `GET /review/stream/{owner}/{repo}/{pr_number}` (SSE)
  - Add per-node callbacks to run_review → emit events

### Notes
- Keep the contract (M3ReviewResponse) itself unchanged and add SSE as a separate endpoint (compatible with the existing polling)
- The frontend connects to m3 directly, without going through m1 (the same structure in which ReviewDetail currently polls m3 directly)

---

## v2-2. Connect to the Team KMS (m0)

### Why It Is Needed
We currently use our own corpus/ (8 local Markdown rules). The team has a separate m0 KMS pipeline (document upload, parsing, chunking, storage in Neo4j/pgVector). In v2, we switch to a structure in which **the team uploads convention documents to m0 and our agent searches them**.

### What Changes (Three Points)
1. m0's ChunkItem has no `rule_id` → since our search is based on rule_id, mapping or extraction logic is needed
2. Switch ingestion.py's source so that it reads m0's output (or the pgVector data loaded by m0) instead of the local corpus
3. Align embedding dimensions — everything is currently standardized on bge-m3 at 1024d, so m0 is compatible if it uses the same model

### Prerequisites
- m0's output format is finalized and the method for assigning rule_id is agreed with the team

---

## v2-3. Full Repository Source Analysis (AST, Coverage, Performance)

### Why It Is Needed
The original design was to "pull in, via AST, the changed PR lines plus every related function around them for analysis." Test coverage and performance analysis were also planned. These three share **a common prerequisite** — the full repository source must be on disk. Currently, m1 does not clone the repository on a PR event and passes **only the diff (the changed lines)** to m3. As a result, all three are disabled or stubbed.

### What to Do
- **AST function context** (the code already exists and is only waiting for input): activated automatically when a checkout path is provided in `repo_meta["files_root"]`. Extracts the full function containing each changed line to enrich the judge input.
- **Measured test coverage** (`/verify/tests` is currently an empty stub): requires running the tests (full code + runner + sandbox).
- **Measured performance analysis** (`/analyze/performance` is currently an empty stub): static analysis of time complexity, N+1, etc.

### Prerequisites
- m1 clones the repository on a PR → passes `files_root` to m3 (a change to the m1 module — requires team agreement)

---

## v2-4. Expand the Corpus Rules

### Why It Is Needed
There are currently 8 rules. Covering more of the issue categories the team actually uses (security, performance) increases practical value. The corpus can be expanded without any code changes simply by adding Markdown and running `make reindex` (a benefit of the hot-swap architecture).

### Candidates
- **Security**: SQL injection (✅ CONV-SQL-008 exists), clickjacking (new — but because it targets frontend code, its fit with the current structure, in which the golden set assumes Python, needs to be reviewed)
- **Performance**: N+1 query (✅ CONV-DB-004 exists), time complexity (new — nested O(n²) loops, etc.)

### Work
- For each rule: write the incident motivation + prohibited pattern + internal remediation guidance → corpus/*.md → reindex
- Add corresponding violating/clean cases to the golden set (Gate 1 label confirmation)

---

## v2-5. LLM-Assisted Analysis for KMS Gap Areas (Two Tiers)

### Why It Is Needed
The current principle is "if the KMS has no rule, report a gap (do not flag)." This is a differentiator ("when it does not know, it says so"), but from a practical standpoint, ignoring gap areas entirely may be a missed opportunity.

### Goal (Two-Tier Structure)
- **Tier 1 (current)**: KMS-grounded findings — rule_id citation + guaranteed string match
- **Tier 2 (new)**: LLM-assisted analysis when the KMS has a gap — "No KMS rule. LLM advisory analysis: O(n²) pattern detected (for reference only)"
  - Severity always fixed at Info
  - Explicitly labeled "not an official rule"
  - Stored separately in the DB with a `source="llm_advisory"` flag

### Notes
- Keep the tiers separate so that Tier 1's 0% hallucination guarantee (string match) is not contaminated by Tier 2
- Adding this changes the labels of the gap PRs (pr_011, pr_012), so Gate 1 must be reconfirmed

## v2-6. Integration with the m4 Curator Agent (Detecting Repeated Mistakes in review_issue)

### Background
m4 reads the review_issue table and, when the same user repeats a mistake with the same keyword+sub_category,
generates a personalized explanation (curator agent). m4 works only if we
load data into review_issue correctly.

### Data Pattern m4 Requires
The curator is triggered when the same github_id + keyword combination recurs three or more times.

### Scenario PRs We Need to Create (Same User, Same Keyword Repeated Three Times)

| keyword | sub_category | Corpus rule | Status |
|---|---|---|---|
| SQL injection | SQL built with f-strings | CONV-SQL-008 | ✅ Already detectable |
| SQL injection | Misuse of cursor.execute() | CONV-SQL-008 | ✅ Corpus addition needed |
| SQL injection | Dynamic ORDER BY sorting | None | ❌ New corpus rule needed |
| N+1 query | N+1 on ForeignKey access | CONV-DB-004 | ✅ Already detectable |
| N+1 query | N+1 on ManyToMany access | CONV-DB-004 | ✅ Already detectable |
| N+1 query | Individual save() inside a loop | CONV-DB-004 | ✅ Already detectable |
| Time complexity | Nested loop O(N²) | None | ❌ New corpus rule needed |
| Time complexity | Linear search in a list O(N) | None | ❌ New corpus rule needed |
| Clickjacking | XFrameOptions not configured | None | ❌ New corpus rule needed |

### Work Order
1. Write the new corpus rules (time complexity, clickjacking, ORDER BY SQL injection)
2. make reindex
3. Create PRs repeated three times per keyword by the same user → load them with ENABLE_DB_WRITE=true
4. Confirm that the m4 curator agent is triggered

### Prerequisites
- Load real review_issue data with ENABLE_DB_WRITE=true
- Repeat PRs three times with the same github_id (same keyword)
- Integration testing with m4 is done with the full team stack running

---

## Priority Summary

| Rank | Item | Size | Dependency |
|---|---|---|---|
| 1 | v2-1 Real-time trace (Phase A) | Half a day | None |
| 2 | v2-4 Corpus expansion | 1 hour per rule | None (hot swap) |
| 3 | v2-1 Real-time trace (Phase B, SSE) | 1–2 days | Phase A |
| 4 | v2-5 LLM Tier 2 | 1 day | Golden set reconfirmation |
| 5 | v2-2 Team KMS connection | 2–3 days | Agreement with m0 |
| 6 | v2-3 Full source analysis | 3–5 days | Agreement on m1 changes |

---

<!-- Korean original below -->

# ROADMAP.md — 앞으로 할 것 (v2+)

> 지금 처리할 버그·잔여는 ISSUES.md. 이 문서는 "나중에 추가/개선할 기능"만.
> 각 항목은 나중에 다시 봐도 "왜 필요한지"가 이해되도록 배경부터 적는다.

---

## v1 완료 상태 (기준선)

- 웹훅 → m1 → m2 → m3(dev3 RAG) → GitHub 코멘트 → DB 적재 → 프론트 trace 표시
- 노드 6개 LangGraph 파이프라인 (claude-sonnet-4-6 + bge-m3 + ChromaDB)
- corpus 8규칙, 골든셋 12 PR, eval 12/12 (탐지율 100%·오탐 0·환각 0·gap 100%)
- 팀 스택 통합 (단일 docker compose, m3 슬롯 교체)

---

## 🌟 v2-1. 실시간 trace 표시 (최우선 — 데모 임팩트)

### 왜 필요한가 (배경)
현재 프론트는 **polling 방식**이다. PR을 올리면 → 백엔드가 분석(수십 초) → 완료된 다음에야 결과를 한 번에 가져온다. 그래서 사용자가 PR을 올리고 웹사이트로 돌아오면 **완료될 때까지 빈 화면을 기다려야** 한다. 분석이 돌고 있는지조차 안 보인다.

지금도 trace 타임라인(⓪→⑤, 각 단계 소요시간)은 결과에 포함돼 있고 프론트에서 렌더된다 — 단 **끝난 뒤에 한 번에** 보인다. (참고: `RAG 파이프라인 실행 흐름` 토글에 ⓪입력수집→①개념추출→②KMS검색→③충분성판단→④규칙판정→⑤코멘트생성이 각 ms와 함께 표시됨)

### 목표 (무엇을 만드는가)
PR을 올리고 웹사이트에 돌아온 순간부터, **분석이 진행되는 단계가 실시간으로 하나씩 채워지는** 것:
```
PR 생성됨
  ↓ (실시간)
⓪ 입력 수집 ✓ (421자)
① 개념 추출 ✓ (36ms, 개념 4개)
② KMS 검색 ... ← 지금 여기 (스피너)
③ 충분성 판단 (대기)
④ 규칙 판정 (대기)
⑤ 코멘트 생성 (대기)
```
이걸 토글로 펼쳐서, 기다리는 동안 "지금 무슨 단계를 하고 있고, 각 단계가 얼마 걸렸는지"를 실시간으로 보여준다.

### 단계적 구현 경로
- **A단계 (반나절, 먼저)**: 로딩 상태 표시
  - 프론트가 GET /review 폴링 중 `found: false`이면 "분석 중..." + 스피너
  - `found: true` 되면 완성된 trace 타임라인으로 전환
  - 실제 단계 진행은 아직 실시간 아님 — 단 "돌아가고 있다"는 건 보임
- **B단계 (1~2일, 진짜 실시간)**: SSE(Server-Sent Events)
  - m3가 각 노드 실행을 마칠 때마다 프론트로 이벤트 푸시
  - 프론트가 받아서 타임라인을 한 칸씩 실시간 채움
  - 엔드포인트: `GET /review/stream/{owner}/{repo}/{pr_number}` (SSE)
  - run_review에 노드별 콜백 추가 → 이벤트 emit

### 주의
- 계약(M3ReviewResponse) 본체는 유지, SSE는 별도 엔드포인트로 추가 (기존 polling 호환)
- m1을 경유하지 않고 프론트가 m3에 직접 연결 (현재 ReviewDetail이 m3 직접 폴링하는 구조 그대로)

---

## v2-2. 팀 KMS(m0) 연결

### 왜 필요한가
현재는 우리 자체 corpus/(로컬 마크다운 8규칙)를 쓴다. 팀에는 m0(문서 업로드·파싱·청킹·Neo4j/pgVector 저장) KMS 파이프라인이 따로 있다. v2에서는 **팀이 m0에 컨벤션 문서를 올리면 우리 에이전트가 그걸 검색**하는 구조로 전환한다.

### 무엇을 바꾸는가 (3포인트)
1. m0의 ChunkItem에는 `rule_id`가 없음 → 우리 검색은 rule_id 기준이므로 매핑 또는 추출 로직 필요
2. ingestion.py가 로컬 corpus 대신 m0 출력(또는 m0가 적재한 pgVector)을 읽도록 소스 전환
3. 임베딩 차원 정합 — 현재 bge-m3 1024d로 통일돼 있으므로 m0도 동일 모델이면 호환

### 전제
- m0 출력 포맷 확정, rule_id 부여 방식 팀 협의

---

## v2-3. 레포 풀 소스 분석 (AST·커버리지·성능)

### 왜 필요한가
원래 설계는 "PR 변경 줄 + 주변 연관 함수 전체를 AST로 끌어와 분석"이었다. 그리고 테스트 커버리지·성능 분석도 계획에 있었다. 그런데 이 셋은 **공통 전제**가 있다 — 레포 전체 소스가 디스크에 있어야 한다. 현재 m1은 PR 이벤트 시 레포를 clone하지 않고 **diff(바뀐 줄)만** m3에 넘긴다. 그래서 셋 다 비활성/스텁 상태다.

### 무엇을 하는가
- **AST 함수 컨텍스트** (코드는 이미 존재, 입력만 대기): `repo_meta["files_root"]`에 체크아웃 경로가 들어오면 자동 활성화. 변경 줄이 속한 함수 전체를 추출해 judge 입력에 보강.
- **테스트 커버리지 실측** (`/verify/tests` 현재 빈 스텁): 테스트 실행(코드 전체 + 러너 + 샌드박스) 필요.
- **성능 분석 실측** (`/analyze/performance` 현재 빈 스텁): 시간복잡도·N+1 등 정적 분석.

### 전제
- m1이 PR 시 레포 clone → `files_root`를 m3에 전달 (m1 모듈 수정 — 팀 협의)

---

## v2-4. corpus 규칙 확장

### 왜 필요한가
현재 8규칙. 팀이 실제로 쓰는 이슈 분류(보안·성능)를 더 넓게 커버하면 실용성이 올라간다. corpus에 마크다운 추가 + `make reindex`만으로 코드 변경 없이 확장된다 (핫스왑 구조의 이점).

### 추가 후보
- **보안**: SQL injection (✅ CONV-SQL-008 있음), clickjacking (신규 — 단 프론트 코드 대상이라 골든셋이 파이썬 전제인 현 구조와 정합 검토 필요)
- **성능**: N+1 query (✅ CONV-DB-004 있음), 시간복잡도 (신규 — O(n²) 중첩 루프 등)

### 작업
- 각 규칙: 사고 동기 + 금지 패턴 + 사내 교정 지시 작성 → corpus/*.md → reindex
- 골든셋에 해당 위반/정상 케이스 추가 (게이트1 라벨 확정)

---

## v2-5. KMS gap 영역 LLM 보조 분석 (2티어)

### 왜 필요한가
현재 원칙은 "KMS에 규칙이 없으면 gap 보고(지적 안 함)"다. 이게 차별점("모르면 모른다")이지만, 실용 관점에선 gap 영역을 완전히 묵살하는 게 아쉬울 수 있다.

### 목표 (2티어 구조)
- **1티어 (현행)**: KMS 근거 지적 — rule_id 인용 + string-match 보장
- **2티어 (신규)**: KMS gap일 때 LLM 보조 분석 — "KMS 규정 없음. LLM 참고 분석: O(n²) 패턴 감지(참고용)"
  - severity는 항상 Info 고정
  - "공식 규정 아님" 명시
  - DB에 `source="llm_advisory"` 플래그로 구분 저장

### 주의
- 1티어의 환각 0% 보장(string-match)이 2티어로 오염되지 않게 분리
- 추가 시 gap PR(pr_011·012) 라벨이 바뀌므로 게이트1 재확정 필요

## v2-6. m4 curator agent 연동 (review_issue 반복 실수 감지)

### 배경
m4는 review_issue 테이블을 읽어서 같은 사용자가 같은 keyword+sub_category 실수를
반복할 때 개인화 설명(curator agent)을 생성한다. 우리가 review_issue에 데이터를
잘 적재해야 m4가 동작한다.

### m4가 원하는 데이터 패턴
같은 github_id + 같은 keyword 조합이 3회 이상 반복될 때 curator 트리거.

### 우리가 만들어야 할 시나리오 PR (같은 사용자, 같은 keyword 3회 반복)

| keyword | sub_category | corpus 규칙 | 상태 |
|---|---|---|---|
| SQL injection | f-string SQL 조립 | CONV-SQL-008 | ✅ 이미 탐지 가능 |
| SQL injection | cursor.execute() 오용 | CONV-SQL-008 | ✅ corpus 추가 필요 |
| SQL injection | ORDER BY 동적 정렬 | 없음 | ❌ corpus 신규 작성 필요 |
| N+1 쿼리 | ForeignKey 접근 N+1 | CONV-DB-004 | ✅ 이미 탐지 가능 |
| N+1 쿼리 | ManyToMany 접근 N+1 | CONV-DB-004 | ✅ 이미 탐지 가능 |
| N+1 쿼리 | 루프 내 개별 save() | CONV-DB-004 | ✅ 이미 탐지 가능 |
| 시간복잡도 | 이중 반복문 O(N²) | 없음 | ❌ corpus 신규 작성 필요 |
| 시간복잡도 | 리스트 선형 탐색 O(N) | 없음 | ❌ corpus 신규 작성 필요 |
| clickjacking | XFrameOptions 미설정 | 없음 | ❌ corpus 신규 작성 필요 |

### 작업 순서
1. corpus 신규 규칙 작성 (시간복잡도, clickjacking, ORDER BY SQL injection)
2. make reindex
3. 같은 사용자로 keyword당 3회 반복 PR 생성 → ENABLE_DB_WRITE=true로 적재
4. m4 curator agent 트리거 확인

### 전제
- ENABLE_DB_WRITE=true 로 실제 review_issue 적재
- 같은 github_id로 PR 3회 반복 (같은 keyword)
- m4와 연동 테스트는 팀 전체 스택 올린 상태에서

---

## 우선순위 요약

| 순위 | 항목 | 규모 | 의존 |
|---|---|---|---|
| 1 | v2-1 실시간 trace (A단계) | 반나절 | 없음 |
| 2 | v2-4 corpus 확장 | 규칙당 1시간 | 없음 (핫스왑) |
| 3 | v2-1 실시간 trace (B단계 SSE) | 1~2일 | A단계 |
| 4 | v2-5 LLM 2티어 | 1일 | 골든셋 재확정 |
| 5 | v2-2 팀 KMS 연결 | 2~3일 | m0 협의 |
| 6 | v2-3 풀 소스 분석 | 3~5일 | m1 수정 협의 |
