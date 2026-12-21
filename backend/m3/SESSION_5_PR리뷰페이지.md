# SESSION 5 — PR Code Review Page (Displaying Analysis Results on Screen) (Prompt to Paste into VS Code)

> Purpose: Turn the currently empty shell **`frontend/src/pages/review/Placeholder.tsx`** into a real page so that
> users can see the **m3 analysis results (verdict, issues, comment)** stored in SESSION_4 on the website.
> → Completes step (1) of the user flow: "visible results on the PR code review page".

> Prerequisites: **SESSION_4 complete** + **restart the original m3 (:8004) with the new code + GITHUB_TOKEN** (the current :8004 runs old code without `/review`). This ensures the `/review` endpoint the page reads from is live. (See [Prerequisite 0] below.)

---

```
You are a senior frontend engineer on our team. Working directory: C:\Users\user\Code-Shepherd\frontend
Follow the existing patterns (React + lib/api.ts + TeamContext + AppLayout + MSW tests).

[Prerequisite 0 — restart backend m3 (bring up the API the page reads from)]
The currently running m3 (:8004) is old code from before SESSION_4 and has no /review endpoint. There is nothing for the page to read, so first:
- Stop the original m3 (:8004) and bring it back up with the new code from SESSION_4.
- Add GITHUB_TOKEN to the runtime environment (reuse the value from webhook-gateway/.env — required for re-posting and querying comments).
- Check: OK if GET http://localhost:8004/review/{owner}/{repo}/{pr_number} responds
  (if there is no stored result, an empty result with found:false + 200 is also expected).
- m1, api-core and the frontend can be left as they are; only m3 needs to be replaced with the new code.
- (To see the PR#4 result on the page, run that PR through once more after the restart, or have it read the DB stored in SESSION_4 as is.)

[Data sources]
- PR list: existing api-core endpoint GET /teams/{teamId}/prs (already reachable via the frontend /api proxy)
  → each PR: github_pr_number, author_login, status, is_lgtm, github_pr_url, submitted_at
- PR detail (review result): m3 GET /review/{owner}/{repo}/{pr_number} (added in SESSION_4)
  → { verdict, comment, issues: [{severity,file,line,message,rule_id,suggestion}] }
  ※ m3 runs on port 8004. Locally, add an m3 path to the vite proxy to reach it (e.g., '/m3-api' → http://localhost:8004).
    Add a proxy entry to vite.config.ts (preserve the existing /api proxy). For the production path, leave only a TODO comment.

[What to build — the real page in pages/review/]
1. PR list (left/top): load and display the current team's PR list via GET /teams/{teamId}/prs
   (PR number, author, status, submission time, lgtm badge). Use the current teamId from TeamContext.
2. Detail on PR selection (right/bottom): call m3 GET /review/... and show
   - **Verdict badge**: lgtm (green) / rework (yellow) / escalate (red)
   - **Issue table**: severity · file:line · rule_id · message · suggestion (colored by severity)
   - **LLM comment**: render the comment body (as Markdown if it is Markdown). A "View on GitHub" link (github_pr_url)
3. Handle loading / empty / error states (if there are no results yet, show "No analysis results / processing"; no fake data).
4. Routing: connect the review route in App.tsx to this page (replacing the current Placeholder). Confirm it is reachable from the sidebar menu.
5. Add call functions to lib/api.ts (reuse the existing fetch wrapper pattern): getTeamPRs(teamId), getReview(owner, repo, prNumber).

[TDD]
- Add mocks for both endpoints to MSW (test/msw/handlers.ts).
- Component tests: render PR list → click a PR → verify the verdict badge, issue table and comment render; verify empty/error states.
- Keep existing frontend tests green (App / AppLayout / AuthGuard).

[Rules]
- Match the design tone of existing pages (DashboardHome / Team). Do not add heavy libraries.
- Do not fill in fake data when none exists (honest empty/processing states).
- If you get stuck, stop and ask. At the end, summarize [changed files / test results / screenshot or screen description].
```

---

## Notes (for the User)
- Once this is done, **clicking a PR on the website displays the m3 analysis results (verdict, issues, comment)** = your user flow (1).
- The data is read from what SESSION_4 stored, so **run SESSION_4 first**.
- The PR list comes from api-core (shared by the website) and the detail from m3 (your results) — two sources combined on one page.
- Locally, m3 (8004) is reached through the vite proxy. (Routing for deployment is handled separately — the local demo comes first for now.)

---

<!-- Korean original below -->

# SESSION 5 — PR 코드리뷰 페이지 (분석 결과를 화면에 표시) (VS Code 복붙용)

> 목적: 지금 빈 껍데기인 **`frontend/src/pages/review/Placeholder.tsx`** 를 진짜 페이지로 만들어서,
> SESSION_4에서 저장한 **m3 분석 결과(판정·이슈·코멘트)** 를 사용자가 웹사이트에서 눈으로 본다.
> → 사용자 입장 플로우의 ① "PR 코드리뷰 페이지에 눈에 보이는 결과" 완성.

> 선행: **SESSION_4 완료** + **원래 m3(:8004)를 새 코드 + GITHUB_TOKEN으로 재시작**(지금 :8004는 옛 코드라 `/review`가 없음). 그래야 페이지가 읽을 `/review`가 살아있음. (아래 [선행 0])

---

```
너는 우리 팀 시니어 프론트엔드 엔지니어다. 작업 디렉토리: C:\Users\user\Code-Shepherd\frontend
기존 패턴(React + lib/api.ts + TeamContext + AppLayout + MSW 테스트)을 따른다.

[선행 0 — 백엔드 m3 재시작 (페이지가 읽을 API 살리기)]
지금 돌아가는 m3(:8004)는 SESSION_4 이전 옛 코드라 /review 엔드포인트가 없다. 페이지가 읽을 게 없으니 먼저:
- 원래 m3(:8004)를 종료하고 SESSION_4의 새 코드로 다시 띄운다.
- 실행 환경에 GITHUB_TOKEN을 넣는다(webhook-gateway/.env 값 재사용 — 코멘트 재게시·조회에 필요).
- 확인: GET http://localhost:8004/review/{owner}/{repo}/{pr_number} 가 응답하면 OK
  (저장된 결과 없으면 found:false 빈 결과 + 200도 정상).
- m1·api-core·프론트는 그대로 둬도 되고, m3만 새 코드로 교체하면 됨.
- (PR#4 결과를 페이지로 보고 싶으면, 재시작 후 그 PR로 한 번 더 흐르게 하거나 SESSION_4에서 저장된 DB를 그대로 읽게 한다.)

[데이터 출처]
- PR 목록: api-core 기존 엔드포인트 GET /teams/{teamId}/prs (프론트 /api 프록시로 이미 접근됨)
  → 각 PR: github_pr_number, author_login, status, is_lgtm, github_pr_url, submitted_at
- PR 상세(리뷰 결과): m3 GET /review/{owner}/{repo}/{pr_number} (SESSION_4에서 추가)
  → { verdict, comment, issues: [{severity,file,line,message,rule_id,suggestion}] }
  ※ m3는 8004 포트. 로컬에선 vite proxy에 m3 경로 추가해서 접근(예: '/m3-api' → http://localhost:8004).
    vite.config.ts 에 프록시 항목 추가(기존 /api 프록시 보존). 프로덕션 경로는 TODO 주석만.

[만들 것 — pages/review/ 의 실제 페이지]
1. PR 리스트(좌측/상단): 현재 팀의 PR 목록을 GET /teams/{teamId}/prs 로 불러와 표시
   (PR번호·작성자·status·제출시각, lgtm 여부 뱃지). TeamContext에서 현재 teamId 사용.
2. PR 선택 시 상세(우측/하단): m3 GET /review/... 호출해서
   - **판정 뱃지**: lgtm(초록)/rework(노랑)/escalate(빨강)
   - **이슈 테이블**: severity · file:line · rule_id · message · suggestion (severity별 색)
   - **LLM 코멘트**: comment 본문 렌더(마크다운이면 마크다운으로). "GitHub에서 보기" 링크(github_pr_url)
3. 로딩/빈상태/에러 상태 처리(결과 아직 없으면 "분석 결과 없음/처리 중" 안내, 가짜 데이터 금지).
4. 라우팅: App.tsx 의 review 라우트를 이 페이지로 연결(현재 Placeholder 대체). 사이드바 메뉴에서 진입되는지 확인.
5. lib/api.ts 에 호출 함수 추가(기존 fetch 래퍼 패턴 재사용): getTeamPRs(teamId), getReview(owner, repo, prNumber).

[TDD]
- MSW(test/msw/handlers.ts)에 두 엔드포인트 mock 추가.
- 컴포넌트 테스트: PR 목록 렌더 → PR 클릭 → 판정 뱃지·이슈 테이블·코멘트 렌더 검증, 빈/에러 상태 검증.
- 기존 프론트 테스트 green 유지(App/AppLayout/AuthGuard).

[지킬 것]
- 디자인은 기존 페이지(DashboardHome/Team) 톤과 맞춤. 과한 라이브러리 추가 금지.
- 데이터 없을 때 가짜로 채우지 말 것(정직한 빈/처리중 상태).
- 막히면 멈추고 물어봐라. 마지막에 [변경파일 / 테스트결과 / 스크린샷 또는 화면 설명] 정리.
```

---

## 참고 (사용자용 메모)
- 이게 끝나면 **웹사이트에서 PR을 클릭하면 m3 분석 결과(판정·이슈·코멘트)가 화면에 뜸** = 네 사용자 플로우 ①.
- 데이터는 SESSION_4가 저장한 걸 읽어오는 거라, **SESSION_4 먼저** 돌려야 함.
- PR 목록은 api-core(웹사이트 공용), 상세는 m3(네 결과) — 출처가 둘이라 페이지에서 합쳐 보여주는 구조.
- 로컬에선 vite 프록시로 m3(8004)에 접근. (배포 땐 라우팅 따로 — 지금은 로컬 데모 우선)
