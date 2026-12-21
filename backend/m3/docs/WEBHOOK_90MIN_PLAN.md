# Plan for the 90-Minute Time-Boxed Webhook Check (D1 — Go/No-Go Decided by Jeonghyeon)

Objective: verify the three pass criteria in brief §2.5 within 90 minutes. **If any one fails → automatic no-go → Streamlit only.**

- [ ] ① The payload includes the diff (or information from which the diff can be retrieved)
- [ ] ② A PR comment POST using the PAT succeeds
- [ ] ③ The ngrok tunnel stays up for 30 minutes

## Preliminary Analysis (Based on Reading the Code, Confirmed Before Execution)

- Source to reuse: `Desktop\Code-Shepherd\backend\m3\webhook-gateway\` (server.py / gateway.py / registry.py)
- A GitHub PR webhook payload contains **no diff body**; it provides `repository.full_name` + `number` →
  the existing `gateway.fetch_pr_diff()` retrieves it with `Accept: application/vnd.github.v3.diff` (the path that satisfies criterion ① is already implemented).
- server.py reads the `.env` in its own folder → for the check, inject the repo root `.env` as environment variables or change the path.
- ngrok: installation via winget confirmed (`ngrok.exe` is on PATH). On the free plan, an authtoken must be registered and the URL changes on every run → a procedure for re-registering the webhook URL right before the demo is needed.
- The existing Postgres loading and pr-comment-agent paths are not used (cut until v2) — the check also bypasses those paths.

## Timeline (90 Minutes Total)

| Time | Task | Pass signal | On failure |
|---|---|---|---|
| 0–10' | Confirm flask in the venv; validate `GITHUB_TOKEN`: `GET /user`, `GET /repos/kskt1234-netizen/code_review_agent` (check only login and permissions in the response; do not print the token) | 200 + push permission | Reissue the PAT (scope: repo) and retry once |
| 10–25' | Create a test branch + one PR in the demo repo → receive the diff via `GET /pulls/{n}` (Accept: v3.diff) | Diff text received = **criterion ①** | Check the API response headers and permissions; if unresolved within 15 minutes, record criterion ① as failed |
| 25–40' | POST a comment on the same PR (`POST /issues/{n}/comments`, deleted after the test) | 201 = **criterion ②** | A 403 indicates a scope problem — reissue the PAT once only |
| 40–55' | Start `ngrok http 5000` (register the authtoken if needed) + start server.py locally (injecting the root .env) → register the URL + secret in GitHub Webhooks → ping/redelivery 200 | Delivery succeeds | If signature verification fails, check once that the secret matches; if it still fails, isolate and test with an empty secret (demo mode) and record the cause |
| 55–85' | Push an empty commit to the test PR (synchronize) → one E2E run of receipt → diff retrieval → comment. Observe that the tunnel stays up during these 30 minutes (monitoring from the 40' start, /health check every 5 minutes) | E2E comment posted + no disconnection = **criterion ③** | If it drops, restart once and observe again; if it recurs, criterion ③ fails |
| 85–90' | Tally the checklist → write the go/no-go recommendation → submit to Jeonghyeon | — | — |

## Scope of the D4 Connection If Go (Agreed in Advance)

Reuse the server.py skeleton + fetch_pr_diff, implement the comment POST directly with urllib (≈20 lines), and replace the analysis call with
the single line `src.graph.run_review()`. The registry/DB/pr-comment-agent code is not brought over.

## If No-Go

Streamlit-only demo (scene 1 is performed in Streamlit). No further webhook attempts — protects D4 time.

---

<!-- Korean original below -->

# 웹훅 90분 타임박스 점검 계획 (D1 — go/no-go는 정현 결정)

목표: 브리프 §2.5 통과 기준 3종을 90분 안에 검증. **하나라도 실패 → 자동 no-go → Streamlit 단독.**

- [ ] ① payload에 diff(또는 diff 조회 가능한 정보) 포함
- [ ] ② PAT로 PR 코멘트 POST 성공
- [ ] ③ ngrok 터널 30분 유지

## 사전 분석 결과 (코드 리딩 기반, 실행 전 확인됨)

- 재사용 원본: `Desktop\Code-Shepherd\backend\m3\webhook-gateway\` (server.py / gateway.py / registry.py)
- GitHub PR 웹훅 payload에는 diff **본문이 없고**, `repository.full_name` + `number` 가 온다 →
  기존 `gateway.fetch_pr_diff()` 가 `Accept: application/vnd.github.v3.diff` 로 조회 (기준 ① 충족 경로 이미 구현됨).
- server.py 는 자기 폴더의 `.env` 를 읽음 → 점검 시 repo 루트 `.env` 를 환경변수로 주입하거나 경로 수정 필요.
- ngrok: winget 설치 확인됨 (`ngrok.exe` PATH 존재). 무료 플랜이면 authtoken 등록 + URL이 실행마다 바뀜 → 시연 직전 webhook URL 재등록 절차 필요.
- 기존 코드 중 Postgres 적재·pr-comment-agent 경로는 사용하지 않음 (v2 컷) — 점검도 그 경로를 우회.

## 타임라인 (총 90분)

| 시각 | 작업 | 통과 신호 | 실패 시 |
|---|---|---|---|
| 0–10' | venv에 flask 확인, `GITHUB_TOKEN` 유효성: `GET /user`, `GET /repos/kskt1234-netizen/code_review_agent` (응답의 login·permissions만 확인, 토큰 미출력) | 200 + push 권한 | PAT 재발급(scope: repo) 후 1회 재시도 |
| 10–25' | 데모 repo에 테스트 브랜치+PR 1개 생성 → `GET /pulls/{n}` (Accept: v3.diff)로 diff 수신 | diff 텍스트 수신 = **기준①** | API 응답 헤더·권한 확인, 15분 내 미해결 시 기준① 실패 기록 |
| 25–40' | 같은 PR에 코멘트 POST (`POST /issues/{n}/comments`, 테스트 후 삭제) | 201 = **기준②** | 403이면 scope 문제 — PAT 재발급 1회만 |
| 40–55' | `ngrok http 5000` 기동(authtoken 필요 시 등록) + server.py 로컬 기동(루트 .env 주입) → GitHub Webhooks에 URL+secret 등록 → ping/redelivery 200 | delivery 성공 | 서명검증 실패면 secret 일치 확인 1회, 그래도 실패면 secret 빈값(데모모드)로 격리 테스트 후 원인 기록 |
| 55–85' | 테스트 PR에 빈 커밋 push(synchronize) → 수신→diff조회→코멘트 E2E 1회. 이 30분간 터널 유지 관찰(40' 기동 기준 모니터링, 5분 간격 /health 체크) | E2E 코멘트 등록 + 끊김 없음 = **기준③** | 끊기면 1회 재기동 후 재관찰, 재발 시 기준③ 실패 |
| 85–90' | 체크리스트 집계 → go/no-go 권고 작성 → 정현에게 제출 | — | — |

## go 시 D4 연결 범위 (미리 합의)

server.py 골조 + fetch_pr_diff 재사용, 코멘트 POST는 urllib 직접 구현(≈20줄), 분석 호출부는
`src.graph.run_review()` 1줄로 교체. registry/DB/pr-comment-agent 코드는 가져오지 않는다.

## no-go 시

Streamlit 단독 시연 (장면1을 Streamlit에서 수행). 웹훅 재도전 없음 — D4 시간 보호.
