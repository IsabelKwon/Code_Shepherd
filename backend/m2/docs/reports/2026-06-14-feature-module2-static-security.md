# Interim Report — 2026-06-14 feature/module2-static-security

## Summary of Changes
- `backend/m2/.gitignore` — added one-off local test scripts (asyncpg_test.py, db_test.py, result.txt, result_all.txt) to gitignore

> The substantive code changes of this session (the COALESCE/pr_number fix in result_persist.py, passing pr_id in orchestrator.py, the scan-results endpoint in main.py, connecting SecurityPage to real data, the /m2-api proxy in vite.config) are included in the previous commit (a47fd3e9).

## Interim Assessment
| Item | Status | Notes |
|------|------|------|
| Feature completeness | Complete | E2E pipeline (analysis → DB → m4) working correctly |
| Tests written | Complete | tests/ 59 passed |
| Documentation updated | Complete | MODULE_CONTRACT.md and reports/ updated |
| No security issues | Complete | Only SQL parameter binding is used |

## What Went Well
- pull_request_id, code_snippet, code_context and name_of_function are stored correctly in the review_issue table (5–16 issues each for PRs 101–106)
- The COALESCE-based pull_request_id lookup by pr_number and the fallback to the latest PR work reliably
- SecurityPage is connected to real data from m2 /scan-results/{pr_id}, with no mock data
- The LLM-judge (mock) and KMS context population pipeline is complete

## Areas for Improvement
- framework/framework_version: currently None because the diff covers only the single file vulnerable.py — resolved automatically once real PR diffs include requirements.txt
- m0 KMS AmbiguousParameterError ($2 IS NULL): the m0 owner needs to be asked to change it to CAST(:category AS text) IS NULL
- webhook 502: an error in m3 /verify/tests — an issue for the m3 owner

## Next Steps
- Agree on the review_issue columns with m4 during Week 5 integration (finalize the severity mapping)
- Verify the real LLM-judge with USE_MOCK_LLM=false + ANTHROPIC_API_KEY set
- Reconfirm the m0 KMS integration (after the CAST bug is fixed)

---

<!-- Korean original below -->

# 중간 보고서 — 2026-06-14 feature/module2-static-security

## 변경 요약
- `backend/m2/.gitignore` — 일회성 로컬 테스트 스크립트(asyncpg_test.py, db_test.py, result.txt, result_all.txt) gitignore 추가

> 이번 세션의 실질적 코드 변경(result_persist.py COALESCE/pr_number 수정, orchestrator.py pr_id 전달, main.py scan-results 엔드포인트, SecurityPage 실데이터 연결, vite.config /m2-api 프록시)은 이전 커밋(a47fd3e9)에 포함됨.

## 중간 평가
| 항목 | 상태 | 비고 |
|------|------|------|
| 기능 구현 완성도 | 완료 | E2E 파이프라인(분석→DB→m4) 정상 |
| 테스트 작성 여부 | 완료 | tests/ 59 passed |
| 문서 업데이트 여부 | 완료 | MODULE_CONTRACT.md, reports/ 갱신 |
| 보안 이슈 없음 | 완료 | SQL 파라미터 바인딩만 사용 |

## 잘 된 점
- review_issue 테이블에 pull_request_id, code_snippet, code_context, name_of_function 정상 저장 (PR 101~106 각 5~16개 이슈)
- COALESCE로 pr_number 기준 pull_request_id 조회, fallback 최신 PR 로직 안정적 동작
- SecurityPage가 목데이터 없이 m2 /scan-results/{pr_id} 실데이터로 연결
- LLM-judge(mock), KMS context 채우기 파이프라인 완성

## 개선 필요 사항
- framework/framework_version: 현재 vulnerable.py 단일 파일 diff라 None — 실 PR diff에 requirements.txt 포함 시 자동 해결
- m0 KMS AmbiguousParameterError($2 IS NULL): m0 담당자에게 CAST(:category AS text) IS NULL 수정 요청 필요
- webhook 502: m3 /verify/tests 오류 — m3 담당자 문제

## 다음 작업
- Week 5 통합 시 m4와 review_issue 칼럼 합의 (severity 매핑 확정)
- USE_MOCK_LLM=false + ANTHROPIC_API_KEY 설정으로 실제 LLM-judge 검증
- m0 KMS 연동 재확인 (CAST 버그 수정 후)
