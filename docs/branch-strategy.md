# Branch Strategy

**Project**: internal knowledge management + new developer onboarding platform  
**Team**: 6 people (1 FE + 5 services)

---

## 1. Branch Structure

```text
main                            ← deployment branch
├── api-core                    ← shared API core
├── dev                         ← integration branch (target of feature/* PRs)
├── feature/module0-kms         ← KMS document pipeline (owner: Dev1)
├── feature/module1-orchestrator← orchestrator + webhook (owner: Dev2)
├── feature/module2-static-security  ← static analysis + security (owner: Dev3)
├── feature/module3-test-performance ← tests + performance (owner: Dev4)
├── feature/module4-curriculum  ← curriculum agent (owner: Dev5)
└── feature/module5-graph-youtube    ← GraphDB + YouTube recommendation (owner: Dev6)
```

---

## 2. Branch per Module

| Module | Branch | Responsibility |
|------|--------|-----------|
| Module 0 | `feature/module0-kms` | KMS document pipeline (PDF/DOCX → pgVector) |
| Module 1 | `feature/module1-orchestrator` | Receiving webhooks, intent classification, coordinating parallel runs |
| Module 2 | `feature/module2-static-security` | ESLint/Pylint, SQL injection/XSS/CSRF detection |
| Module 3 | `feature/module3-test-performance` | Coverage measurement, N+1 query detection |
| Module 4 | `feature/module4-curriculum` | 3-way verdict, GitHub comments, Slack escalation |
| Module 5 | `feature/module5-graph-youtube` | Neo4j entity extraction, YouTube learning recommendations |

---

## 3. Development Flow

### Regular Development (Weeks 2~4)

```text
feature/{module}
    │
    │  (build the feature + write unit tests)
    ▼
Open a PR (feature/* → dev)
    │
    │  (code review — at least 1 approval)
    ▼
Merge into dev
```

### Integration Week (Week 5)

```text
dev
└── integration/week5          ← integration branch for Week 5 only
      ├── feature/dev1-real-connect
      ├── feature/dev2-real-connect
      └── feature/dev3-real-connect

integration branch → E2E check → dev → main
```

---

## 4. Branch Naming Rules

```text
# New feature
feature/module{N}-{feature-summary}
e.g. feature/module0-parser-quality-loop
     feature/module2-sql-injection-scan

# Bug fix
fix/module{N}-{bug-summary}
e.g. fix/module1-kms-empty-result

# Frontend
feature/fe-{feature-name}
e.g. feature/fe-pr-review-dashboard

# Integration (Week 5)
integration/week5
```

---

## 5. PR Rules

### PR Targets

```text
feature/* → dev        (regular development)
integration/* → dev    (integration week)
dev → main             (deployment, team lead approval required)
```

### PR Checklist

```text
□ Unit tests pass (mock-based, no real DB/LLM)
□ Output Contract changed → update docs/MODULE_CONTRACT.md + notify owners of affected modules
□ src/common/state.py changed → state it in the PR description + notify all modules
□ Attach the harness result or the LangSmith trace_id
□ At least 1 code review approval
```

### Never Do

```text
✗ Push directly to main
✗ Change files owned by another module without agreement
✗ --force push (only as an exception, after team lead approval)
✗ --no-verify (bypassing hooks)
✗ Auto-merge code (a human always makes the final decision on a PR)
```

---

## 6. Weekly Milestones

| Week | Branch state | Done when |
|------|------------|-----------|
| Week 1 | feature/* created | DB schema agreed, API contract document finished, seed data INSERTed |
| Week 2~3 | feature/* in development | Runs on its own + unit tests pass |
| Week 4 | feature/* → dev PR | Real document → stored in pgVector confirmed |
| Week 5 | integration/week5 | PR submitted → comment posted confirmed E2E |
| Week 6 | dev → main | Full demo scenario works |
