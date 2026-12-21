# pr-comment-agent TASKS — Code Review Aggregation + LLM Comment Writing

> Scope: combine the M2+M3 results to determine a verdict → generate a personalized LLM comment → post it to the GitHub PR.
> Slack, KMS-RAG and DB storage are out of scope (to be added later if needed).

## Task B1. contracts.py
- **Models**: `CombinedIssue`, `Verdict` (Literal lgtm/rework/escalate), 
  `ReviewReport` (verdict, summary, comment_md, escalation_needed)
- **Red tests**:
  - ReviewReport is created successfully
  - Invalid verdict value → ValidationError
  - Summary counts are calculated automatically
- **Completion criteria**: 4+ PASS

## Task B2. config/settings.py
- Constants:
  - `CRITICAL_ESCALATE_THRESHOLD = 1`
  - `MAJOR_REWORK_THRESHOLD = 3`
  - `SKILL_LEVELS = {"junior", "mid", "senior"}`
  - `LLM_MODEL = "gpt-4o-mini"`
- env:
  - `OPENAI_API_KEY` (or ANTHROPIC/GOOGLE)
  - `GITHUB_TOKEN`
  - `GITHUB_REPO` (e.g. "team/proj")
- **Red tests**: confirm that the thresholds and SKILL_LEVELS exist
- **Completion criteria**: 3+ PASS

## Task B3. aggregator.py ★ Core of the Code Review
- **Input**: `List[AgentOutput]` (0–2 from M2 + 2 from M3)
- **Output**: `(combined_issues, verdict, summary)`
- **Logic**:
  - Validate scan_id consistency (ValueError if they differ)
  - Deduplicate by the (rule_id, file, line) key
  - Count by severity
  - verdict: Critical ≥ 1 → "escalate" / Major ≥ 3 → "rework" / else → "lgtm"
- **Red tests (positive and negative)**:
  - Combining 2 AgentOutputs → accurate issue total
  - Duplicates with the same (rule_id, file, line) → reduced to 1
  - 1 Critical → escalate
  - 3 Major → rework
  - 2 Major + 5 Minor → lgtm
  - Empty input → lgtm + 0 issues
  - Different scan_ids → ValueError
- **Completion criteria**: 7+ PASS

## Task B4. llm_refiner.py ★ Core of Comment Writing
- **Input**: `combined_issues`, `verdict`, `developer (skill_level)`
- **Output**: Markdown string (PR comment body)
- **Approach**:
  - API key available → structured LLM output
  - No key → heuristic template (by severity, using suggestion as is)
- **Tone by skill_level**:
  - junior: detailed + example code + why it is a problem + next steps
  - mid: key points + suggested improvement
  - senior: one-line summary
- **Markdown structure** (the comment is written in Korean; English glosses shown):
  ```
  ## 🤖 자동 리뷰 ({verdict} · Major {n} · Minor {m})      ("Automated review")
  
  ### {sev_emoji} {severity}: {rule_id} ({file}:{line})
  {message}
  
  💡 {suggestion}
  ```
- **Red tests** (LLM calls mocked):
  - junior + N+1 → the comment includes example code + a friendly explanation
  - senior + the same → a short one-liner
  - No issues → "리뷰 통과 ✅" ("Review passed ✅") message
  - No key → heuristic (clean, without example code)
  - Every issue.suggestion is included in the body
- **Completion criteria**: 5+ PASS

## Task B5. github_poster.py
- **Input**: `pr_url` (or owner/repo/pr_num), `comment_body`
- **Output**: ID of the posted comment, or the dry-run result
- **Approach**:
  - GITHUB_TOKEN available → post the PR comment with PyGitHub or requests
  - No token → dry run: save to `.dry_run_comments/PR-{n}.md`
- **Red tests** (all mocked):
  - Token available → verify that PyGitHub create_issue_comment is called
  - No token → dry-run file is created
  - 401 response → clear error message
  - Empty comment → no attempt to post
- **Completion criteria**: 4+ PASS

## Task B6. main.py — Orchestration
- **Input**: `List[AgentOutput]`, `Developer`, `pr_url`
- **Output**: `ReviewReport` (verdict, summary, comment_md, gh_response)
- **Flow**: aggregator → llm_refiner → github_poster
- **Red tests** (mocked):
  - Normal flow: aggregator, llm and github each called once
  - escalate verdict → ReviewReport.escalation_needed=True
  - LLM failure → heuristic fallback; the flow is not interrupted
  - GitHub failure → error propagated (or dry-run fallback)
- **Completion criteria**: 4+ PASS

## Task B7. validation/eval.py + fixtures
- **fixtures**: `sample_outputs.json` (4 AgentOutputs combining M2+M3)
- **expected**: expected verdict + issue counts
- **Red tests**:
  - main(fixtures) → matches expected
  - Verify that the dry-run file is created
- **Completion criteria**: 3+ PASS

## ✅ MVP Completion Criteria
- All of B1–B7 PASS
- `py main.py` → outputs a verdict for the fixtures + generates a dry-run comment

## 🔜 Future Extensions (Out of Scope)
- C1. kms_rag.py (RAG over internal documents)
- C2. slack_notifier.py (Critical → notify a senior engineer)
- C3. issue_persister.py (load into PostgreSQL)
- C4. harness.py (LangSmith instrumentation)

---

<!-- Korean original below -->

# pr-comment-agent TASKS — 코드 리뷰 종합 + LLM 코멘트 작성

> 스코프: M2+M3 결과 합쳐서 verdict 판정 → 개인화 LLM 코멘트 생성 → GitHub PR 등록.
> Slack/KMS-RAG/DB저장은 스코프 밖 (필요시 추후 확장).

## Task B1. contracts.py
- **모델**: `CombinedIssue`, `Verdict` (Literal lgtm/rework/escalate), 
  `ReviewReport` (verdict, summary, comment_md, escalation_needed)
- **Red 테스트**:
  - ReviewReport 정상 생성
  - verdict 잘못된 값 → ValidationError
  - summary 카운트 자동 계산
- **완료기준**: 4+ PASS

## Task B2. config/settings.py
- 상수:
  - `CRITICAL_ESCALATE_THRESHOLD = 1`
  - `MAJOR_REWORK_THRESHOLD = 3`
  - `SKILL_LEVELS = {"junior", "mid", "senior"}`
  - `LLM_MODEL = "gpt-4o-mini"`
- env:
  - `OPENAI_API_KEY` (or ANTHROPIC/GOOGLE)
  - `GITHUB_TOKEN`
  - `GITHUB_REPO` (예: "team/proj")
- **Red 테스트**: 임계값·SKILL_LEVELS 존재 확인
- **완료기준**: 3+ PASS

## Task B3. aggregator.py ★ 코드 리뷰 핵심
- **입력**: `List[AgentOutput]` (M2 0~2개 + M3 2개)
- **출력**: `(combined_issues, verdict, summary)`
- **로직**:
  - scan_id 일관성 검증 (다르면 ValueError)
  - (rule_id, file, line) 키로 중복 제거
  - severity별 카운트
  - verdict: Critical ≥ 1 → "escalate" / Major ≥ 3 → "rework" / else → "lgtm"
- **Red 테스트 (긍정·부정)**:
  - 2 AgentOutput 합치기 → 이슈 합계 정확
  - 같은 (rule_id, file, line) 중복 → 1개로
  - Critical 1 → escalate
  - Major 3 → rework
  - Major 2 + Minor 5 → lgtm
  - 빈 입력 → lgtm + 0 이슈
  - scan_id 다름 → ValueError
- **완료기준**: 7+ PASS

## Task B4. llm_refiner.py ★ 코멘트 작성 핵심
- **입력**: `combined_issues`, `verdict`, `developer (skill_level)`
- **출력**: markdown 문자열 (PR 코멘트 본문)
- **방식**:
  - API 키 있음 → LLM 구조화 출력
  - 키 없음 → 휴리스틱 템플릿 (severity별 + suggestion 그대로 사용)
- **skill_level 톤**:
  - junior: 상세 + 예시 코드 + 왜 문제인가 + 다음 단계
  - mid: 핵심 + 개선안
  - senior: 한 줄 요약
- **마크다운 구조**:
  ```
  ## 🤖 자동 리뷰 ({verdict} · Major {n} · Minor {m})
  
  ### {sev_emoji} {severity}: {rule_id} ({file}:{line})
  {message}
  
  💡 {suggestion}
  ```
- **Red 테스트** (LLM 호출은 mock):
  - junior + N+1 → 코멘트에 예시 코드 + 친절한 설명
  - senior + 같은 → 짧은 한 줄
  - 빈 이슈 → "리뷰 통과 ✅" 메시지
  - 키 없음 → 휴리스틱 (예시 코드 없이 깔끔)
  - 모든 issue.suggestion 본문에 포함
- **완료기준**: 5+ PASS

## Task B5. github_poster.py
- **입력**: `pr_url` (또는 owner/repo/pr_num), `comment_body`
- **출력**: 등록된 코멘트 ID 또는 dry-run 결과
- **방식**:
  - GITHUB_TOKEN 있음 → PyGitHub 또는 requests로 PR comment 등록
  - 토큰 없음 → dry-run: `.dry_run_comments/PR-{n}.md`에 저장
- **Red 테스트** (전부 mock):
  - 토큰 있음 → PyGitHub create_issue_comment 호출 검증
  - 토큰 없음 → dry-run 파일 생성
  - 401 응답 → 명확한 에러 메시지
  - 빈 코멘트 → 등록 시도 안 함
- **완료기준**: 4+ PASS

## Task B6. main.py — 오케스트레이션
- **입력**: `List[AgentOutput]`, `Developer`, `pr_url`
- **출력**: `ReviewReport` (verdict, summary, comment_md, gh_response)
- **흐름**: aggregator → llm_refiner → github_poster
- **Red 테스트** (mock):
  - 정상 흐름: aggregator·llm·github 각 1회 호출
  - escalate verdict → ReviewReport.escalation_needed=True
  - llm 실패 → 휴리스틱 폴백, 흐름 안 끊김
  - github 실패 → 에러 전파 (또는 dry-run 폴백)
- **완료기준**: 4+ PASS

## Task B7. validation/eval.py + fixtures
- **fixtures**: `sample_outputs.json` (M2+M3 합쳐 4개 AgentOutput)
- **expected**: 예상 verdict + 이슈 카운트
- **Red 테스트**:
  - main(fixtures) → expected와 일치
  - dry-run 파일 생성 검증
- **완료기준**: 3+ PASS

## ✅ MVP 완성 기준
- B1~B7 전부 PASS
- `py main.py` → fixtures로 verdict 출력 + dry-run 코멘트 생성

## 🔜 추후 확장 (스코프 밖)
- C1. kms_rag.py (사내 문서 RAG)
- C2. slack_notifier.py (Critical → 시니어 알림)
- C3. issue_persister.py (PostgreSQL 적재)
- C4. harness.py (LangSmith 계측)
