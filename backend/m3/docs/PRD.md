# PRD — Dev3 Code Review Agent (5-Day MVP)

> Master instruction: [DEV3_MVP_KICKOFF.md](../DEV3_MVP_KICKOFF.md) (the brief takes precedence in the event of a conflict)
> Written: D1 (2026-06-12) · Status: awaiting contract approval (Gate 2)

## 1. One-Line Definition

An agent that receives a PR diff and posts review comments **grounded solely in the internal KMS conventions**.
It reviews against **our company's standards** rather than general industry standards, and when it does not know, it says so.

## 2. Differentiators (Three Points to Prove in the Demo)

1. **Citations grounded in the KMS** — every finding includes a rule_id, clause (§) and source link. Quoted text string-matches the original corpus text (hallucination rate verified automatically).
2. **Honest guideline gap reporting** — when no guideline exists, the agent does not fabricate one; it produces a gap report + a proposed new guideline.
3. **Hot swap** — simply editing a corpus document + `make reindex` changes the verdict on the same PR, with no code changes.

## 3. Scope

**In (MVP, D+5)**: an in-house mini KMS (5–8 Markdown files + local Chroma), a six-node LangGraph pipeline, a 12-PR golden set + automated evaluation harness, a Streamlit demo, live GitHub webhook comments (if go), and an AST-based N+1 auxiliary signal (D4 stretch, automatically cut at 14:00).

**Out (v2 — not to be mentioned during the MVP)**: integration with the team KMS and orchestrator, Neo4j, Postgres, GitHub Actions, multi-agent. The integration interface is fixed by the contracts/ schemas — v2 connects through these schemas.

## 4. Architecture

```mermaid
flowchart LR
    subgraph IN["Input adapters"]
        WH["webhook_adapter<br/>(Flask + ngrok, if go on D4)"]
        ST["streamlit_adapter"]
        HV["eval/harness<br/>(golden/ 12 PRs)"]
    end

    subgraph PIPE["LangGraph pipeline — claude-sonnet-4-6 · temp 0 · disk cache"]
        N0["⓪ assemble_input"] --> N1["① extract_concepts<br/>concepts + 3 synonyms + queries"]
        N1 --> N2["② retrieve<br/>top-k 5/query, dedup"]
        N2 --> N3{"③ check_sufficiency"}
        N3 -- "requery (once overall)" --> N2
        N3 -- proceed --> N4["④ judge — single CoT<br/>check plan → clause comparison → false positive check"]
        N3 -- gap --> N5
        N4 --> N5["⑤ compose_comment"]
    end

    subgraph KMS["Mini KMS (hot-swap path)"]
        C["corpus/*.md<br/>5–8 rules"] -- "make reindex" --> I["src/ingestion.py<br/>chunks by § → text-embedding-3-small"]
        I --> V[("Chroma (local)")]
    end

    WH --> N0
    ST --> N0
    HV --> N0
    V --> N2
    N5 --> O1["POST PR comment<br/>(GITHUB_TOKEN)"]
    N5 --> O2["Streamlit rendering"]
    N5 --> O3["Gap report + proposed new guideline"]
    HV -.-> R["Metrics report: detection rate / false positives /<br/>hallucination rate / guideline gap accuracy"]
```

State and node I/O contract: [contracts/README.md](../contracts/README.md) (to be frozen at Gate 2).

## 5. Pipeline Behavior Specification

| Step | Core behavior | Default (subject to D3 tuning) |
|---|---|---|
| ⓪ | diff + full text of changed files → pr_context (judge input is reduced to the context around the function) | — |
| ① | The LLM extracts the concepts to check from the PR + 3 synonyms per concept + generates search queries | 3 synonyms |
| ② | Chroma top-k 5 per query, dedup by rule_id+section | top-k 5 |
| ③ | LLM relevance yes/no — proceed / requery (once across the pipeline) / gap. If insufficient, update State.queries with **rewritten queries** → re-search in ② (re-searching with identical queries is prohibited) | 1 requery |
| ④ | Single CoT: check plan → clause-to-code comparison → false positive check (exception clauses). Chunk cap 8, max_tokens 2000 | Cap 8 |
| ⑤ | findings → comment with cited sources / gap → honest report + proposed new guideline | One tone template |

Cost rules (brief §9): disk cache keyed by sha256(model + prompt), Anthropic prompt caching (fixed prefix first), partial run modes, and a conditional Haiku review for ⑤ only on D4 (④ stays on Sonnet permanently).

## 6. Convention Corpus — Eight Candidate Rules (Detailed in Session C, Reviewed by Jeonghyeon)

> Design principle: not general best practices, but **company-specific rules motivated by a fictional incident history**. They may deliberately diverge from global standards. Template: [corpus/README.md](../corpus/README.md)

| rule_id | Rule (summary) | Fictional incident motivation | sev | Scene |
|---|---|---|---|---|
| CONV-API-001 | Synchronous `requests` inside async functions prohibited → `httpx.AsyncClient` mandatory. **§4 exception: one-off batches in `scripts/` and `batch/` excluded** | 2025-11 Black Friday: event loop blocking pushed payment p99 to 12 seconds | Major | **1·2·4** |
| CONV-TIME-002 | `datetime.now()`/`utcnow()` prohibited → `common.timeutil.now()` mandatory | 2025-03 double counting in settlement (time zone mismatch between two servers) | Major | Backup violation |
| CONV-LOG-003 | `print()` and f-string logging prohibited → `struct_logger.log(event=...)` | 2024-12 PII leaked in plaintext logs (the masking filter exists only in struct_logger) | Major | Backup violation |
| CONV-DB-004 | ORM/query calls inside loops prohibited → batch retrieval | 2025-06 a single dashboard PR increased DB QPS 40-fold | Major | Linked to AST stretch |
| CONV-DEP-005 | `lodash` imports prohibited → internal `ts-stdlib` | 2024-09 JS utilities consolidated after a typosquatting confusion incident | Minor | Corpus realism |
| CONV-ERR-006 | Bare `except`/silent `pass` prohibited → `errors.report(err_code=...)` | 2025-01 payment failures silently swallowed for four hours | Major | Backup violation |
| CONV-CFG-007 | Direct `os.getenv` calls prohibited → `config.from_env()` validating loader | 2025-08 production deployed with a staging key | Minor | Violation/clean variant |
| CONV-SQL-008 | SQL built with f-strings prohibited → parameter binding | 2024-07 injection flagged in a penetration test | Major | Violation/clean variant |

- **Scene 4 hot-swap design**: write CONV-API-001 §1 as "use **httpx** instead of synchronous requests," and during the demo edit only the document to "httpx → **aiohttp**" → reindex → the PR using httpx flips from clean to violation.
- **Scene 3 gap design**: deliberately leave an area out of the corpus (e.g. rules on `subprocess` usage).

## 7. Golden Set & Metrics (Gates 1 and 4)

Composition: 6 violations / 1 clean by exception / 3 ordinary clean / 2 gaps = **12 PRs** ([golden/README.md](../golden/README.md); the 11 vs. 12 discrepancy in the brief is resolved during label review).

| Metric | Definition | Target |
|---|---|---|
| Detection rate | Share of the 6 violations caught with the correct rule_id | 6/6 |
| False positives | Number of violations raised on the 4 clean PRs (including 1 exception) | 0 |
| Hallucination rate | Share of findings failing the checks: cited rule_id exists + rule_quote is in the chunk + evidence string-matches the diff | 0% |
| Guideline gap accuracy | Both gap PRs reported as gaps | 2/2 |

Run with a single `make eval` command; failure logs are saved as JSON (eval/runs/) → causes are classified and reported. Wording for figures in the presentation falls under Gate 4.

## 8. The Four Demo Scenes (Presentation Order Fixed — Brief §7)

1. **Violation detection**: PR with requests inside async → a comment citing "CONV-API-001 §1" (a live PR if the webhook is a go; Streamlit if no-go)
2. **False positive avoidance**: batch PR in scripts/, same pattern → §4 exception clause applies; not flagged or Info
3. **Guideline gap**: a pattern not covered by the KMS → gap report + proposed new guideline
4. **Hot swap**: edit the corpus "httpx → aiohttp" → `make reindex` → rerun the same PR → the verdict changes

Demo target repo: `kskt1234-netizen/-dev3-demo` (a dedicated demo repo, separate from this repo; demo PRs are created there).

**Hot-swap restore procedure**: after the demo, always run `git checkout corpus/ && make reindex`. Never run `make eval` while the hot swap is in effect (corpus modified) — it contaminates the golden set metrics.

## 9. Schedule (Summary of Brief §6)

D1 skeleton + contracts + webhook check ∥ B harness ∥ C corpus and golden set → D2 straight-line E2E + integration → D3 branching and tuning → D4 Streamlit, hot swap, webhook, final measurement → D5 bug fixes only.

## 10. Risks

| Risk | Mitigation |
|---|---|
| API outage or limit during the demo | Disk cache makes rehearsal input free and deterministically replayable + recorded backup |
| Embedding API outage | Embedding cache (.cache/embed); reindex is run in advance before the demo |
| ngrok tunnel disconnects | The fixed domain (phonics-underwent-scrounger.ngrok-free.dev) keeps the URL unchanged. No re-registration needed. If it drops, simply restart `make webhook`. If no-go, Streamlit only |
| Hot-swap restore missed | `git checkout corpus/ && make reindex` is mandatory after the demo. If not restored, eval metrics are contaminated (no eval during the swap) |
| LangGraph version pitfalls | Pinned in requirements.txt + use only the syntax in examples/langgraph_reference.py |
| Golden set or contract drift | Frozen at Gates 1 and 2; the harness validates the schemas |
| ~~Leaked API keys~~ | **Done**: all four keys rotated and the repo switched to private. Cleaning up the force-push history is deferred (v2 filter-repo) — agreed on D1 given the risks around dead keys and worktree references. |

---

<!-- Korean original below -->

# PRD — Dev3 코드리뷰 에이전트 (5일 MVP)

> 마스터 지시문: [DEV3_MVP_KICKOFF.md](../DEV3_MVP_KICKOFF.md) (충돌 시 브리프 우선)
> 작성: D1 (2026-06-12) · 상태: 계약 승인 대기 (게이트 2)

## 1. 한 줄 정의

PR diff를 받아 **사내 KMS 컨벤션에 근거해서만** 리뷰 코멘트를 다는 에이전트.
세상 기준이 아니라 **우리 회사 기준**으로 보고, 모르면 모른다고 한다.

## 2. 차별점 (시연으로 증명할 3가지)

1. **KMS 근거 인용** — 모든 지적에 rule_id·조항(§)·출처 링크. 인용 문구는 코퍼스 원문과 string-match (환각률 자동 검증).
2. **지침공백 정직 보고** — 지침이 없으면 지어내지 않고 gap 리포트 + 신규 지침 제안.
3. **핫스왑** — 코퍼스 문서 수정 + `make reindex` 만으로, 코드 변경 없이 같은 PR의 판정이 바뀜.

## 3. 스코프

**In (MVP, D+5)**: 자체 미니 KMS(마크다운 5~8개 + 로컬 Chroma), 노드 6개 LangGraph 파이프라인, 골든셋 12 PR + 자동 평가 하네스, Streamlit 데모, (go 시) GitHub 웹훅 라이브 코멘트, AST N+1 보조 신호(D4 stretch, 14:00 자동 컷).

**Out (v2 — MVP 기간 언급 금지)**: 팀 KMS·오케스트레이터 통합, Neo4j, Postgres, GitHub Actions, 멀티 에이전트. 통합 인터페이스는 contracts/ 스키마로 고정 — v2는 이 스키마로 붙는다.

## 4. 아키텍처

```mermaid
flowchart LR
    subgraph IN["입력 어댑터"]
        WH["webhook_adapter<br/>(Flask + ngrok, D4 go시)"]
        ST["streamlit_adapter"]
        HV["eval/harness<br/>(golden/ 12 PR)"]
    end

    subgraph PIPE["LangGraph 파이프라인 — claude-sonnet-4-6 · temp 0 · 디스크 캐시"]
        N0["⓪ assemble_input"] --> N1["① extract_concepts<br/>개념+동의어3+질의"]
        N1 --> N2["② retrieve<br/>top-k 5/query, dedup"]
        N2 --> N3{"③ check_sufficiency"}
        N3 -- "requery (전체 1회)" --> N2
        N3 -- proceed --> N4["④ judge — 단일 CoT<br/>검사계획→조항대조→오탐점검"]
        N3 -- gap --> N5
        N4 --> N5["⑤ compose_comment"]
    end

    subgraph KMS["미니 KMS (핫스왑 경로)"]
        C["corpus/*.md<br/>규칙 5~8개"] -- "make reindex" --> I["src/ingestion.py<br/>§단위 청크 → text-embedding-3-small"]
        I --> V[("Chroma (로컬)")]
    end

    WH --> N0
    ST --> N0
    HV --> N0
    V --> N2
    N5 --> O1["PR 코멘트 POST<br/>(GITHUB_TOKEN)"]
    N5 --> O2["Streamlit 렌더"]
    N5 --> O3["gap 리포트 + 신규 지침 제안"]
    HV -.-> R["지표 리포트: 탐지율 / 오탐 /<br/>환각률 / 지침공백 정확도"]
```

상태·노드 I/O 계약: [contracts/README.md](../contracts/README.md) (게이트 2 동결 대상).

## 5. 파이프라인 동작 명세

| 단계 | 핵심 동작 | 기본값 (D3 튜닝 대상) |
|---|---|---|
| ⓪ | diff + 변경 파일 전문 → pr_context (judge 입력은 함수 주변 컨텍스트로 다이어트) | — |
| ① | LLM이 PR에서 검사 대상 개념 추출 + 동의어 3개/개념 + 검색 질의 생성 | 동의어 3 |
| ② | 질의별 Chroma top-k 5, rule_id+section 기준 dedup | top-k 5 |
| ③ | LLM relevance yes/no — proceed / requery(전 파이프라인 1회) / gap. 불충분 시 **재작성 질의**로 State.queries 갱신 → ② 재검색 (동일 질의 재검색 금지) | 재질의 1회 |
| ④ | 단일 CoT: 검사계획 → 조항-코드 대조 → 오탐 점검(예외조항). 청크 캡 8, max_tokens 2000 | 캡 8 |
| ⑤ | findings → 출처 인용 코멘트 / gap → 정직 보고 + 신규 지침 제안 | 톤 템플릿 1안 |

비용 규칙(브리프 §9): 디스크 캐시 sha256(모델+프롬프트), Anthropic 프롬프트 캐싱(고정 프리픽스 앞), 부분 실행 모드, D4에 ⑤만 조건부 Haiku 검토(④는 영구 Sonnet).

## 6. 컨벤션 코퍼스 — 후보 규칙 8개 (세션 C 구체화, 정현 검수)

> 설계 원칙: 일반 모범사례가 아니라 **가상 사고 이력이 동기인 회사 특수 규칙**. 세계 표준과 일부러 어긋나도 됨. 템플릿: [corpus/README.md](../corpus/README.md)

| rule_id | 규칙 (요지) | 가상 사고 동기 | sev | 장면 |
|---|---|---|---|---|
| CONV-API-001 | async 함수 안 동기 `requests` 금지 → `httpx.AsyncClient` 강제. **§4 예외: `scripts/`·`batch/` 일회성 배치 제외** | 2025-11 블랙프라이데이: 이벤트루프 블로킹으로 결제 p99 12초 | Major | **1·2·4** |
| CONV-TIME-002 | `datetime.now()`/`utcnow()` 금지 → `common.timeutil.now()` 강제 | 2025-03 정산 이중집계 (서버 2대 TZ 불일치) | Major | 백업 위반 |
| CONV-LOG-003 | `print()`·f-string 로깅 금지 → `struct_logger.log(event=...)` | 2024-12 PII 평문 로그 유출 (마스킹 필터가 struct_logger에만 있음) | Major | 백업 위반 |
| CONV-DB-004 | 루프 내 ORM/쿼리 호출 금지 → 일괄 조회 | 2025-06 대시보드 PR 1건이 DB QPS 40배 | Major | AST stretch 연계 |
| CONV-DEP-005 | `lodash` 임포트 금지 → 사내 `ts-stdlib` | 2024-09 타이포스쿼팅 오인 소동 후 JS 유틸 일원화 | Minor | 코퍼스 현실감 |
| CONV-ERR-006 | bare `except`/조용한 `pass` 금지 → `errors.report(err_code=...)` | 2025-01 결제 실패 4시간 무음 삼킴 | Major | 백업 위반 |
| CONV-CFG-007 | `os.getenv` 직접 호출 금지 → `config.from_env()` 검증 로더 | 2025-08 스테이징 키로 프로드 배포 | Minor | 위반/정상 변형 |
| CONV-SQL-008 | f-string SQL 조립 금지 → 파라미터 바인딩 | 2024-07 모의해킹 인젝션 지적 | Major | 위반/정상 변형 |

- **장면4 핫스왑 설계**: CONV-API-001 §1을 "동기 requests 대신 **httpx** 사용"으로 써 두고, 시연에서 "httpx → **aiohttp**"로 문서만 수정 → reindex → httpx를 쓴 PR이 정상→위반으로 뒤집힘.
- **장면3 gap 설계**: 코퍼스에 없는 영역(예: `subprocess` 사용 규정)을 일부러 비워 둔다.

## 7. 골든셋 & 지표 (게이트 1·4)

구성: 위반 6 / 예외정상 1 / 일반정상 3 / gap 2 = **12 PR** ([golden/README.md](../golden/README.md), 브리프 표기 11↔12 불일치는 라벨 검수 때 확정).

| 지표 | 정의 | 목표 |
|---|---|---|
| 탐지율 | 위반 6 중 올바른 rule_id로 잡은 비율 | 6/6 |
| 오탐 | 정상 4(예외 1 포함)에 violation 낸 건수 | 0 |
| 환각률 | 인용 rule_id 실존 + rule_quote가 청크에 + evidence가 diff에 string-match 실패 비율 | 0% |
| 지침공백 정확도 | gap 2를 gap으로 보고 | 2/2 |

`make eval` 1줄 실행, 실패 로그 JSON(eval/runs/) → 원인 분류 후 보고. 수치의 발표 문구는 게이트 4.

## 8. 시연 4장면 (발표 순서 고정 — 브리프 §7)

1. **위반 탐지**: async 내 requests PR → 「CONV-API-001 §1」 인용 코멘트 (웹훅 go면 라이브 PR, no-go면 Streamlit)
2. **오탐 회피**: scripts/ 배치 PR, 같은 패턴 → §4 예외조항 적용, 미지적/Info
3. **지침공백**: KMS에 없는 패턴 → gap 리포트 + 신규 지침 제안
4. **핫스왑**: corpus "httpx→aiohttp" 수정 → `make reindex` → 같은 PR 재실행 → 판정 변경

데모 타깃 repo: `kskt1234-netizen/-dev3-demo` (전용 데모 repo — 이 repo와 분리, 데모 PR을 여기에 생성).

**핫스왑 원복 절차**: 시연 후 반드시 `git checkout corpus/ && make reindex` 실행. 핫스왑 상태(corpus 수정됨)로 `make eval` 절대 금지 — 골든셋 지표 오염.

## 9. 일정 (브리프 §6 요약)

D1 골격+계약+웹훅점검 ∥ B하네스 ∥ C코퍼스·골든셋 → D2 직선 E2E+통합 → D3 분기·튜닝 → D4 Streamlit·핫스왑·웹훅·최종측정 → D5 버그픽스만.

## 10. 리스크

| 리스크 | 완화 |
|---|---|
| 시연 중 API 장애/한도 | 디스크 캐시로 리허설 입력 0원·결정적 재생 + 녹화 백업 |
| 임베딩 API 장애 | 임베딩 캐시(.cache/embed), reindex는 시연 전 사전 실행 |
| ngrok 터널 끊김 | 고정 도메인(phonics-underwent-scrounger.ngrok-free.dev) URL 불변. 재등록 절차 불필요. 끊기면 `make webhook` 재기동만. no-go 시 Streamlit 단독 |
| 핫스왑 원복 누락 | 시연 후 `git checkout corpus/ && make reindex` 필수. 미원복 시 eval 지표 오염 (스왑 중 eval 금지) |
| LangGraph 버전 함정 | requirements.txt 핀 + examples/langgraph_reference.py 문법만 사용 |
| 골든셋·계약 드리프트 | 게이트 1·2 동결, 하네스가 스키마 검증 |
| ~~유출된 API 키~~ | **완료**: 키 4종 로테이션 완료, repo private 전환 완료. force-push 이력 정리 보류(v2 filter-repo) — 죽은 키·worktree 참조 리스크로 D1 합의. |
