# SESSION C (Plan) — "One Step" at Repository Registration: Webhook + Token Automation (Stage 2)

> Goal (user flow, stage 2): **When a demo repository is registered on the website, the setup currently done by hand completes automatically.**
> Today a person does each step manually: (1) start ngrok and copy the address, (2) register the GitHub webhook manually, (3) set GITHUB_TOKEN manually.
> → Handle all of this **with a single registration**. (Recommended to start after the core deliverables, SESSION_4 and 5, are complete.)

> ⚠️ This is still a "plan". Once an approach (A/B below) is chosen, it will be converted into an execution session.

---

## Three Manual Steps Today → Automation Targets
| # | Today (manual) | After automation |
|---|---|---|
| 1 | Add the webhook directly in the GitHub repository Settings | **Webhook created automatically** at repository registration (GitHub API) |
| 2 | ★ **Put GITHUB_TOKEN into .env manually** | **Token obtained automatically** (below) → used for comment posting and webhook creation |
| 3 | Start ngrok, copy the public address → paste into the webhook URL | **Public URL handled automatically** (deployment, or delivery via a GitHub App) |

---

## ★ Token Automation (the Part Added in This Request)
Today, the `GITHUB_TOKEN` used for comment posting is placed in webhook-gateway/.env by a person and reused.
With automation, **users do not need to create a token themselves**; the system obtains an authorized token during login/installation and uses it.
This single token serves two purposes: **(a) webhook creation** (admin:repo_hook) and **(b) PR comment posting** (repo / pull_request write).

---

## Two Approaches (Choose One)

### A. GitHub App (Recommended — the Standard for Operations and Scale)
- When a user **installs the App on a repository** → GitHub **registers the webhook automatically** and issues an **installation token** (short-lived, scoped to the repository, secure).
- Comments are posted with that token. **Users never create a token themselves.**
- Pros: the most automated and secure option (least privilege, automatic expiry). Cons: requires implementing App registration + installation + the JWT → installation token exchange flow (some initial setup).

### B. Expanded OAuth Scopes (the Quick Path)
- Request **additional `repo` + `admin:repo_hook` scopes** in the existing GitHub login (OAuth) → **store the access_token** received at login.
- At repository registration, use that token to **create the webhook** + **post comments**.
- Pros: fast, since it reuses the existing OAuth flow. Cons: user tokens must be stored (security considerations), and permissions are broad (all of the user's repositories).
- ⚠️ api-core currently **discards the OAuth access_token without storing it** and uses narrow scopes → both need to change.

---

## What to Build (Common to Both Approaches + Areas of Ownership)
1. **Obtain the token** — A: App installation token exchange / B: expanded OAuth scopes + token storage (api-core auth)
2. **Create the webhook automatically** — call `POST /repos/{owner}/{repo}/hooks` at repository registration (secret, PR events and URL set automatically) (api-core)
3. **Public URL** — deploy the backend (fixed public address) or use App delivery (infrastructure). For local-only use, an ngrok auto-start script can substitute
4. **Connect the token to posting** — have m3's github_poster use **the obtained token** instead of the manual GITHUB_TOKEN (m3 — a small change)

> Areas: mainly **api-core (authentication, webhook creation, token storage)** + **frontend (registration UI)** + **m3 (connecting the posting token)** + **infrastructure (deployment / App)**.
> → This is not m3's work alone; it **requires team collaboration** (especially api-core and infrastructure). That is why the core (4 and 5) comes first and this follows.

---

## Decisions Required (Before Starting)
1. **A (GitHub App) vs. B (expanded OAuth)** — A if operations are in view, B for a quick demo.
2. **Public URL**: where will the backend be deployed? (Once deployed, ngrok itself is unnecessary.) Or automate local + ngrok for the time being?
3. **Who owns api-core / infrastructure** — this is outside m3, so coordinate with the responsible teammates.

---

## Status
- [ ] Choose approach A/B
- [ ] Decide the public URL approach
- [ ] Coordinate with the api-core owner
- → Once decided, convert this document into an **execution session (SESSION_C)**

> Priority: **SESSION_4 (comments and persistence) → SESSION_5 (page) → (then) this automation.** Ship the core deliverables first and layer convenience automation on top.

---

<!-- Korean original below -->

# SESSION C (계획) — 레포 등록 시 "한방에": 웹훅 + 토큰 자동화 (Stage 2)

> 목표(사용자 플로우 2단계): **데모레포를 웹사이트에서 등록할 때, 지금 손으로 하는 셋업이 자동으로 끝나게.**
> 지금은 사람이 일일이: ① ngrok 켜서 주소 복사 ② GitHub 웹훅 수동 등록 ③ GITHUB_TOKEN 수동 세팅.
> → 이걸 **등록 한 번으로** 처리. (핵심 결과물 SESSION_4·5 끝난 뒤 착수 권장)

> ⚠️ 이건 아직 "계획"이다. 접근법(아래 A/B) 하나를 정하면 그때 실행 세션으로 바꾼다.

---

## 지금 수동인 것 3개 → 자동화 대상
| # | 지금(수동) | 자동화 후 |
|---|---|---|
| 1 | GitHub 레포 Settings에서 웹훅 직접 추가 | 레포 등록 시 **웹훅 자동 생성** (GitHub API) |
| 2 | ★ **GITHUB_TOKEN 수동으로 .env에 넣기** | **토큰 자동 획득**(아래) → 코멘트 게시·웹훅 생성에 사용 |
| 3 | ngrok 켜서 공개주소 복사 → 웹훅 URL에 넣기 | **공개 URL 자동**(배포 or GitHub App이 배달) |

---

## ★ 토큰 자동화 (이번에 추가 요청한 부분)
지금은 코멘트 게시용 `GITHUB_TOKEN`을 사람이 webhook-gateway/.env에 넣어 재사용 중.
자동화하면 **사용자가 토큰을 따로 만들 필요 없이**, 로그인/설치 과정에서 시스템이 알아서 권한 있는 토큰을 받아 쓴다.
이 토큰 하나로 두 가지에 씀: **(a) 웹훅 생성** (admin:repo_hook) **(b) PR 코멘트 게시** (repo/pull_request write).

---

## 접근법 2가지 (하나 선택)

### A. GitHub App (권장 — 운영/확장에 정석)
- 사용자가 **App을 레포에 설치**하면 → GitHub이 **웹훅을 자동 등록**해주고, **설치 토큰(installation token)** 을 발급(짧은 수명·레포 한정·안전).
- 그 토큰으로 코멘트 게시. **사용자가 토큰을 직접 만들 일 없음.**
- 장점: 가장 자동·안전(최소 권한·자동 만료). 단점: App 등록 + 설치 + JWT→설치토큰 교환 플로우 구현 필요(초기 셋업 좀 있음).

### B. OAuth 스코프 확장 (빠른 길)
- 지금 GitHub 로그인(OAuth)에 **`repo` + `admin:repo_hook` 스코프 추가**로 요청 → 로그인 시 받은 **access_token을 저장**.
- 레포 등록 시 그 토큰으로 **웹훅 생성** + **코멘트 게시**.
- 장점: 기존 OAuth 흐름 재사용이라 빠름. 단점: 사용자 토큰을 저장해야 함(보안 고려), 권한이 넓음(사용자 전체 repo).
- ⚠️ 현재 api-core는 OAuth access_token을 **저장 안 하고 버림** + 스코프도 좁음 → 둘 다 바꿔야 함.

---

## 만들 것 (접근법 무관 공통 + 영역)
1. **토큰 확보** — A: App 설치토큰 교환 / B: OAuth 스코프 확장 + 토큰 저장 (api-core auth)
2. **웹훅 자동 생성** — 레포 등록 시 `POST /repos/{owner}/{repo}/hooks` 호출(secret·이벤트 PR·URL 자동) (api-core)
3. **공개 URL** — 백엔드 배포(고정 공개주소) 또는 App 배달 사용 (인프라). 로컬만이면 ngrok 자동기동 스크립트로 대체 가능
4. **게시에 토큰 연결** — m3 github_poster가 수동 GITHUB_TOKEN 대신 **확보한 토큰**을 쓰게 (m3 — 작은 변경)

> 영역: 주로 **api-core(인증·웹훅생성·토큰저장)** + **frontend(등록 UI)** + **m3(게시 토큰 연결)** + **인프라(배포/App)**.
> → 네 m3만의 일이 아니라 **팀 협업 필요**(특히 api-core·인프라). 그래서 핵심(4·5) 먼저, 이건 그 뒤.

---

## 결정 필요 (착수 전)
1. **A(GitHub App) vs B(OAuth 확장)** — 운영까지 보면 A, 빨리 데모면 B.
2. **공개 URL**: 백엔드를 어디 배포? (배포되면 ngrok 자체가 불필요) 아니면 당분간 로컬+ngrok 자동화?
3. **누가 api-core/인프라 담당** — 이 부분은 m3 밖이라 담당 팀원과 협의.

---

## 상태
- [ ] 접근법 A/B 선택
- [ ] 공개 URL 방식 결정
- [ ] api-core 담당 협의
- → 정해지면 이 문서를 **실행 세션(SESSION_C)** 으로 변환

> 우선순위: **SESSION_4(코멘트·저장) → SESSION_5(페이지) → (그 다음) 이 자동화.** 핵심 결과물부터 띄우고 편의 자동화는 그 위에.
