# Dev3 TASKS — TDD Module Breakdown

> One task at a time. Do not start the next task until the current one passes. Every task includes the negative cases from PRD §5.4.

## Task 1. contracts.py
- **Input**: none (Pydantic model definitions)
- **Output**: `RepoInfo`, `Developer`, `Dev3Context`, `Dev3Input`, `Issue`, `SummaryCount`, `AgentOutput`
- **Red tests**:
  - `Issue(severity="WrongValue", ...)` → ValidationError
  - `AgentOutput(... metrics={"coverage_line": 0.2}, ...)` is created successfully
  - `AgentOutput.summary.major += 1` works
- **Completion criteria**: 5+ model creation/validation tests PASS

## Task 2. config/settings.py
- **Input/output**: centralize the constants
- **Red tests**: 
  - `COVERAGE_THRESHOLD == 0.80`, and `DB_CALL_NAMES` contains a narrow set (query/execute/filter/fetchone/fetchall/scalar)
- **Completion criteria**: 3+ tests that import the constants and check their defaults PASS
- **§18 principle**: start DB_CALL_NAMES narrow (expansion is optional)

## Task 3. assemble/output.py
- **Input**: `task_id, scan_id, pr_id, agent, issues[], metrics, execution_ms`
- **Output**: `AgentOutput`
- **Red tests**:
  - No issues → all summary counts are 0
  - Accurate severity counts (3 Critical, 2 Major, 5 Minor)
  - metrics=None allowed for the performance agent
- **Completion criteria**: 4+ PASS

## Task 4. test_verification/coverage.py
- **Input**: `repo_path` (`coverage.json` must be present)
- **Output**: `(list[Issue], metrics: dict | None)`
- **Red tests** (both positive and negative):
  - 20% line coverage → TEST-001 Major + coverage_line=0.2
  - 90% line coverage → 0 issues
  - No coverage.json → ([], None)
  - num_statements=0 → metrics empty or None
  - Branch data present → coverage_branch is computed
  - Function coverage computed via AST (if only the def line executes, func is 0.0)
- **Completion criteria**: 6+ PASS

## Task 5. test_verification/missing_funcs.py
- **Input**: `repo_path`, `changed`
- **Output**: `list[Issue]`
- **Red tests**:
  - Both function bodies executed → 0
  - One function body not executed → 1 (that function only)
  - ★ **Only the def lines executed and the bodies not executed → both must be caught** (trap case)
  - No coverage.json → graceful 0
- **Completion criteria**: 4+ PASS, including the def-line trap test

## Task 6. performance/nplus1.py
- **Input**: `repo_path`, `changed`
- **Output**: `list[Issue]` (PERF-002 Major)
- **Red tests (positive)**:
  - `.query()` inside a for loop → 1 issue
  - while + `.execute()` → 1 issue
  - Nested loop + inner `.filter()` → 1 issue
- **Red tests (negative — the traps found yesterday)**:
  - ★ `.get()` / `.all()` / `.first()` / `.count()` inside a loop → **0 issues** (excluded from DB_CALL_NAMES)
  - A single `.query()` outside a loop → 0 issues
  - Self-reference `self.query()` → 0 issues
  - Ordinary arithmetic inside a loop → 0 issues
- **Completion criteria**: 7+ PASS; **there must be more negative cases than positive ones**

## Task 7. performance/complexity.py
- **Input**: `repo_path`, `changed`
- **Output**: `list[Issue]` (PERF-001)
- **Red tests**:
  - No loops → 0
  - A single loop → 0
  - Double nesting → 1 Minor (O(n²))
  - Triple nesting → 1 Major (O(n³))
  - Two adjacent, non-nested single loops → 0
  - List comprehension → treated as a single loop (0)
- **Completion criteria**: 6+ PASS

## Task 8. filter/diff_filter.py
- **Input**: `pr_diff: str` / `issues, changed, repo_path`
- **Output**: `changed: dict[str, set[int]]` / filtered `issues`
- **Red tests**:
  - Hunk parsing: only `+` lines are added to changed
  - file=="(전체)" ("(all)") or line==None → always kept
  - Issues in files outside the diff → dropped
  - Issues within the function scope of a changed line (1-hop) → kept
- **Completion criteria**: 5+ PASS

## Task 9. main.py (run)
- **Input**: `Dev3Input`, (optional `repo_path`)
- **Output**: `list[AgentOutput]` (test_verification + performance)
- **Red tests** (detectors mocked):
  - Mocked detector results → exactly 2 AgentOutputs returned
  - If one detector raises an Exception → only that detector's result is an empty list; the rest are normal
  - scan_id/pr_id are passed through accurately during assembly
- **Completion criteria**: 4+ PASS

## Task 10. validation/eval.py
- **Input**: `outputs` (list[AgentOutput])
- **Output**: scoring report
- **Red tests**:
  - Run with the fixture → compare with expected_output.json → recall 1.0 / false_alarm 0.0
  - Extra issue in a fake output → false_positive increases
  - Issue removed from a fake output → false_negative increases
- **Completion criteria**: 3+ PASS + PASS against the actual fixture

## ✅ MVP Completion Criteria
- All of Tasks 1–10 PASS
- `py main.py` → fixture input → JSON output with 5 issues
- `py validation/eval.py` → recall 1.0 / false_alarm 0.0 / PASS
- Negative case tests pass for every detector

## 🔜 Next Steps (After the MVP)
- Task 11. prepare/repo.py (clone)
- Task 12. prepare/sandbox.py (Docker)
- Task 13. persist.py (SQLite + persist_pg on GCP)
- Task 14. tracing.py
- Task 15. edge_cases.py + memory_leak.py (heuristic + LLM)
- Task 16. harness.py (LangSmith)
- Task 17. Handoff for permanent generation of M4 scan_summaries
- Task 18. Live integration with M6 Dev1/Dev4

---

<!-- Korean original below -->

# Dev3 TASKS — TDD 모듈 분해

> 한 번에 한 태스크. 통과 전엔 다음 시작 X. 매 태스크는 PRD §5.4 부정 케이스 포함.

## Task 1. contracts.py
- **입력**: 없음 (Pydantic 모델 정의)
- **출력**: `RepoInfo`, `Developer`, `Dev3Context`, `Dev3Input`, `Issue`, `SummaryCount`, `AgentOutput`
- **Red 테스트**:
  - `Issue(severity="WrongValue", ...)` → ValidationError
  - `AgentOutput(... metrics={"coverage_line": 0.2}, ...)` 정상 생성
  - `AgentOutput.summary.major += 1` 동작
- **완료기준**: 모든 모델 생성/검증 테스트 5+ PASS

## Task 2. config/settings.py
- **입력/출력**: 상수 일원화
- **Red 테스트**: 
  - `COVERAGE_THRESHOLD == 0.80`, `DB_CALL_NAMES`가 좁은 집합(query/execute/filter/fetchone/fetchall/scalar) 포함
- **완료기준**: 상수 import + 기본값 확인 테스트 3+ PASS
- **§18 원칙**: DB_CALL_NAMES는 좁게 시작 (확장은 옵션)

## Task 3. assemble/output.py
- **입력**: `task_id, scan_id, pr_id, agent, issues[], metrics, execution_ms`
- **출력**: `AgentOutput`
- **Red 테스트**:
  - 빈 이슈 → summary 모두 0
  - severity 카운트 정확 (3 Critical 2 Major 5 Minor)
  - performance agent에 metrics=None 허용
- **완료기준**: 4+ PASS

## Task 4. test_verification/coverage.py
- **입력**: `repo_path` (`coverage.json` 있어야 함)
- **출력**: `(list[Issue], metrics: dict | None)`
- **Red 테스트** (긍정·부정 둘 다):
  - 라인 20% → TEST-001 Major + coverage_line=0.2
  - 라인 90% → 0 issue
  - coverage.json 없음 → ([], None)
  - num_statements=0 → metrics 비우거나 None
  - branch 데이터 있음 → coverage_branch 산출
  - func 커버리지 AST 계산 (def-line만 실행이면 func 0.0)
- **완료기준**: 6+ PASS

## Task 5. test_verification/missing_funcs.py
- **입력**: `repo_path`, `changed`
- **출력**: `list[Issue]`
- **Red 테스트**:
  - 두 함수 본문 다 실행 → 0
  - 한 함수 본문 미실행 → 1 (그 함수만)
  - ★ **def 줄만 실행되고 본문 미실행 → 둘 다 잡혀야 함** (함정 케이스)
  - coverage.json 없음 → graceful 0
- **완료기준**: 4+ PASS, def-line 함정 테스트 포함

## Task 6. performance/nplus1.py
- **입력**: `repo_path`, `changed`
- **출력**: `list[Issue]` (PERF-002 Major)
- **Red 테스트 (긍정)**:
  - for 루프 안 `.query()` → 1 issue
  - while + `.execute()` → 1 issue
  - 중첩 루프 + 내부 `.filter()` → 1 issue
- **Red 테스트 (부정 — 어제 발견한 함정)**:
  - ★ 루프 안 `.get()` / `.all()` / `.first()` / `.count()` → **0 issue** (DB_CALL_NAMES에서 제외)
  - 루프 밖 단일 `.query()` → 0 issue
  - `self.query()` 자기참조 → 0 issue
  - 루프 안 일반 산술 → 0 issue
- **완료기준**: 7+ PASS, **부정 케이스가 긍정보다 많아야 함**

## Task 7. performance/complexity.py
- **입력**: `repo_path`, `changed`
- **출력**: `list[Issue]` (PERF-001)
- **Red 테스트**:
  - 루프 없음 → 0
  - 단일 루프 → 0
  - 이중 중첩 → 1 Minor (O(n²))
  - 삼중 중첩 → 1 Major (O(n³))
  - 비중첩 인접 단일 루프 2개 → 0
  - list comprehension → 단일 루프로 간주 (0)
- **완료기준**: 6+ PASS

## Task 8. filter/diff_filter.py
- **입력**: `pr_diff: str` / `issues, changed, repo_path`
- **출력**: `changed: dict[str, set[int]]` / 필터된 `issues`
- **Red 테스트**:
  - 헌크 파싱: `+`줄만 changed에 추가
  - file=="(전체)" 또는 line==None → 무조건 유지
  - diff 밖 파일 이슈 → drop
  - 바뀐 줄의 함수 범위(1-hop) 안 이슈 → 유지
- **완료기준**: 5+ PASS

## Task 9. main.py (run)
- **입력**: `Dev3Input`, (옵션 `repo_path`)
- **출력**: `list[AgentOutput]` (test_verification + performance)
- **Red 테스트** (탐지기는 mock):
  - mocked 탐지기 결과 → 정확히 2개 AgentOutput 반환
  - 한 탐지기가 Exception 던지면 → 그 탐지기 결과만 빈 리스트, 나머지 정상
  - assemble 시 scan_id/pr_id 정확히 전달
- **완료기준**: 4+ PASS

## Task 10. validation/eval.py
- **입력**: `outputs` (list[AgentOutput])
- **출력**: 채점 리포트
- **Red 테스트**:
  - fixture로 run → expected_output.json과 비교 → recall 1.0 / false_alarm 0.0
  - 가짜 출력에 추가 이슈 → false_positive 증가
  - 가짜 출력에서 이슈 제거 → false_negative 증가
- **완료기준**: 3+ PASS + 실제 fixture에 대해 PASS

## ✅ MVP 완성 기준
- Task 1~10 전부 PASS
- `py main.py` → fixture 입력 → JSON 5 이슈 출력
- `py validation/eval.py` → recall 1.0 / false_alarm 0.0 / PASS
- 각 탐지기의 부정 케이스 테스트 통과

## 🔜 다음 단계 (MVP 이후)
- Task 11. prepare/repo.py (clone)
- Task 12. prepare/sandbox.py (Docker)
- Task 13. persist.py (SQLite + persist_pg GCP)
- Task 14. tracing.py
- Task 15. edge_cases.py + memory_leak.py (heuristic + LLM)
- Task 16. harness.py (LangSmith)
- Task 17. M4 scan_summaries 영구 생성 핸드오프
- Task 18. M6 Dev1/Dev4 실연동
````
