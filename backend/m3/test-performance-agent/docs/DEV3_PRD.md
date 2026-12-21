# Test Verification + Performance Analysis Module (Dev3) — PRD

**Version**: v1.0
**Date**: 2026-05-28
**Owner**: Dev3
**Status**: MVP in progress (core pipeline, Docker measurement, GCP loading and tracing verified)
**Reference documents**: `DEV3_TECH_SPEC.md` (implementation design) · master `PRD_조직지식관리_온보딩_플랫폼.md` (Organizational Knowledge Management & Onboarding Platform PRD)

> This PRD is limited to the Dev3 module. Because Dev3 is **an analysis agent called by the orchestrator (Dev1)** rather than a REST service, it focuses on **inter-agent data contracts** and **visualizations of the detection logic and workflow** instead of "API endpoints."

---

## 1. Product Overview

### 1.1 One-Line Definition
A **parallel analysis agent** that receives a new developer's PR code, automatically analyzes **test sufficiency** and **performance issues**, and generates standard issue JSON that it passes to the evaluation agent (Dev4).

### 1.2 Background and Problem
- Senior engineers spend one to two hours a day reviewing new hires' PRs and give the same feedback repeatedly (N+1, missing tests).
- Test coverage and performance anti-patterns are hard for people to catch by eye every time, and are often missed.
- Sending entire code bases to an LLM leads it to flag the wrong places (hallucination) and wastes money.

### 1.3 Dev3's Role
> Dev3 is **not "the one who writes review opinions" but "the one who produces the evidence for reviews (test and performance data)."**

- The pass/fail verdict belongs to **Dev4**. Dev3 produces **only issue facts**.
- Security, conventions and static analysis belong to **Dev2**. Dev3 handles **only testing and performance**.
- Core demo scenario = **N+1 query detection (F-PERF-02, P0)**.

### 1.4 Goals and Success Metrics (Initial Targets · To Be Adjusted After Measurement on the Label Set)

> The figures below are **initial targets**. They will be recalibrated against measured results as the label set grows. Items grounded in the master PRD/design are marked "Confirmed"; proposed values are marked "Provisional."

| Goal | Metric | Target | Basis |
|------|-----------|--------|------|
| Detection accuracy | Recall (share of ground-truth issues detected, on the label set) | ≥ 0.9 | Provisional (to be confirmed once the label set is available) |
| False positive suppression | false_alarm_rate (share of false positives in the output) | ≤ 0.10 | Confirmed (DESIGN `FALSE_ALARM_THRESHOLD`) |
| Coverage measurement accuracy | Error of measured % vs. ground-truth % | ≤ ±3 pp | Provisional (actual error expected ≈ 0 because it is measured with pytest-cov) |
| Analysis latency | PR received → result returned (Dev3 alone) | ≤ 30 seconds | Confirmed (master PRD non-functional requirement) |
| Tolerance of partial failure | Remaining results returned even if one detector fails | 100% | Confirmed (design principle `return_exceptions=True`) |

### 1.5 How Dev3 Differs from the Other Devs — Distinguishing Features (Why Dev3 Is Distinctive)

| Point of difference | What is specific to Dev3 | Why it matters |
|---|---|---|
| **Execution-based measurement** | The other Devs only perform static analysis, documentation and verdicts. **Only Dev3 actually runs the new hire's code in Docker to measure coverage** | Estimating without measuring risks hallucination and misjudgment |
| **Division of labor between AST and LLM** | Strict separation of facts (AST: loops, call locations) and judgment (LLM: Big O, edge cases, leaks) | Addresses accuracy, cost and hallucination at the same time |
| **Zero human intervention (no HITL)** | Dev1 and Dev4 include a human review step. Dev3 **completes automatically within 30 seconds with three layers of self-verification** | The only path by which new hires receive immediate feedback |
| **Tolerance of partial failure** | Six detectors run independently in parallel; if one fails, the rest survive (`return_exceptions=True`) | Robust to LLM instability and infrastructure failures |
| **Source of learning data for new hires** | Dev3's `metrics` (coverage, Major trends) are the direct source for **Dev5's growth graphs and curriculum progression criteria** | The entire learning system is only as accurate as Dev3 |
| **Core demo scenario** | Automatic N+1 detection (PERF-002) — the part with the greatest presentation impact belongs to Dev3 | A visible indicator of the project's success |

→ **In one line**: Dev3 is *"the only agent that actually runs and measures the PR."* While the other Devs stay with static analysis, documentation and verdicts, only Dev3 runs the real code in an isolated container.

---

## 2. Position in the Pipeline

```mermaid
flowchart LR
    PR["New hire submits a GitHub PR"] --> D1
    subgraph ORC["Dev1 orchestrator"]
        D1["Receive webhook · classify intent · KMS search<br/>create scan_executions row → issue scan_id"]
    end
    D1 -->|"task_id·scan_id·pr_diff·repo·developer"| PAR
    subgraph PAR["Four analysis agents (asyncio.gather · 60-second budget)"]
        direction TB
        D2A["Dev2 static analysis"]
        D2B["Dev2 security scan"]
        D3A["Dev3 test verification ★"]
        D3B["Dev3 performance analysis ★"]
    end
    PAR -->|"4 AgentOutputs (sharing scan_id)"| D4
    D4["Dev4 evaluation<br/>LGTM / rework / escalation"] --> OUT["GitHub comment · Slack · Dev5 feedback loop"]

    style D3A fill:#cde,stroke:#369,stroke-width:2px
    style D3B fill:#cde,stroke:#369,stroke-width:2px
```

| Counterpart | Direction | What is exchanged |
|------|------|------------|
| **Dev1** | Input ← | `task_id`, `scan_id`, `pr_id`, `pr_diff`, `repo{clone_url,commit_sha,test_command}`, `developer` |
| **Dev2** | Shared | Writes to the same DB tables with the same `scan_id` · shares the Docker sandbox |
| **Dev4** | Output → | 2 `AgentOutput`s (`test_verification`, `performance`) as JSON |
| **Dev5** | Indirect | Aggregates Dev3's `scan_issues` → `mistake_patterns` → Dev1 provides context for the next PR |

---

## 3. Core Design Principles

```mermaid
flowchart TD
    subgraph P1["① AST = facts / LLM = judgment"]
        A1["Extract structure (loops, functions, calls) precisely with AST"] --> A2["LLM handles only judgment, explanation and suggestions"]
        A2 --> A3["Anything measurable is measured with tools<br/>(prevents hallucination)"]
    end
    subgraph P2["② Tolerance of partial failure"]
        B1["Six detectors independently in parallel"] --> B2["If one fails, replace it with an empty result<br/>and pass the rest to Dev4"]
    end
    subgraph P3["③ Intersection with the diff"]
        C1["Check the entire project"] --> C2["Flag only the scope of functions the new hire changed<br/>(legacy excluded)"]
    end
    subgraph P4["④ Honesty"]
        D1["Do not invent numbers when measurement is impossible"] --> D2["Report 'unable to measure' honestly"]
    end
```

1. **AST = fact extraction / LLM = judgment and explanation.** Coverage, N+1 locations and nested loops are facts with definite answers → handled with tools. Edge case reasoning and final Big O determination → handled by the LLM.
2. **Tolerance of partial failure.** `asyncio.gather(return_exceptions=True)` — the rest survive even if one detector times out or raises an exception.
3. **Intersection with the diff.** Execution scope = the entire repository (required for coverage); flagging scope = the changed functions + 1 hop.
4. **Honesty.** When measurement is impossible, for example because dependency installation fails, report "unable to measure" instead of inventing numbers.

---

## 4. User Stories

### P0 — Required (MVP)
```
US-DEV3-01: When a new hire opens a PR, test coverage (against an 80% line threshold) and
            the presence of N+1 queries are analyzed automatically within 30 seconds and reported as issues.
US-DEV3-02: Dev4 can collect Dev3's test and performance results in one go using a single scan_id.
US-DEV3-03: New hires are flagged only for the parts they changed, and are not burdened with issues in legacy code.
US-DEV3-04: Even if one detector fails, the remaining analysis results are delivered normally (tolerance of partial failure).
```

### P1 — Next Phase
```
US-DEV3-05: Receive suggestions for functions without tests and for missing edge cases (null, 0, negative values, boundaries).
US-DEV3-06: Receive points of O(n²) or higher complexity and suspected memory leaks, together with suggested improvements.
US-DEV3-07: The verification layer automatically scores the false positive rate and coverage accuracy to track quality.
```

---

## 5. Functional Requirements

### 5.1 Test Verification (F-TEST)

| ID | Requirement | Priority | Module | Method | severity / rule_id |
|----|----------|:---:|------|------|------|
| F-TEST-01 | Coverage measurement (line/branch/function) | **P0** | `coverage.py` | Docker `pytest --cov` → coverage.json | metrics |
| F-TEST-02 | Coverage < 80% is Major | **P0** | `coverage.py` | Line < 0.80 | Major / `TEST-001` |
| F-TEST-03 | Detection of missing edge cases | P1 | `edge_cases.py` | Structured LLM output | Minor / `TEST-003` |
| F-TEST-04 | Suggestions for functions without tests | P1 | `missing_funcs.py` | AST functions ∖ executed functions | Minor / `TEST-004` |

### 5.2 Performance Analysis (F-PERF)

| ID | Requirement | Priority | Module | Method | severity / rule_id |
|----|----------|:---:|------|------|------|
| F-PERF-01 | Time complexity estimation (O(n²) and above) | P1 | `complexity.py` | AST nested loops + final Big O by the LLM | O(n²) Minor · O(n³)+ Major / `PERF-001` |
| F-PERF-02 | N+1 query detection | **P0** | `nplus1.py` | AST: DB calls inside a loop body | Major / `PERF-002` |
| F-PERF-03 | Memory leak patterns | P1 | `memory_leak.py` | AST leak patterns + LLM review | Minor / `PERF-003` |
| F-PERF-04 | Bottleneck detection and optimization suggestions | P2 | (next version) | — | — |

### 5.3 Validation (Checking the Scorer)

| ID | Requirement | Priority | Module |
|----|----------|:---:|------|
| F-VAL-01 | Validation of coverage measurement accuracy | P1 | `validation/eval.py` |
| F-VAL-02 | Tracking false alarms in performance analysis | P1 | `validation/eval.py` |

> **Severity mapping summary**: coverage < 80% → Major (TEST-001), N+1 → Major (PERF-002), O(n²) → Minor · O(n³)+ → Major (PERF-001), edge cases/missing functions/memory leaks → Minor. Critical rarely arises in Dev3's area (security = Dev2).

### 5.4 Negative Cases by Detector — "What Must Not Be Flagged" (For Writing TDD Red Tests)

> Each detector must pass not only **positive cases (must be flagged) but also negative cases (must not be flagged)**. The following are the negative cases that must be included in TDD, plus pitfalls found in actual measurement.

**nplus1 (PERF-002)**
- A single DB call outside a loop → 0 issues
- Do not flag self-referencing methods such as `self.query()` (e.g. a `query()` method in a test class)
- ⚠️ **Found in actual measurement (6 false positives on icecream yesterday)**: `.get/.all/.first/.count` collide with ordinary method names. Start with `DB_CALL_NAMES` **narrowed to `{query, execute, filter, fetchone, fetchall, scalar}`**. For greater precision, add constraints based on the context of the call target (`.session/.db/.cursor/.engine`)
- A simple loop with only arithmetic/string manipulation → 0 issues

**complexity (PERF-001)**
- A single loop (O(n)) → 0 issues
- Two adjacent, non-nested loops → 0 issues
- A list/dict comprehension `[f(x) for x in xs]` → treated as a single loop (0 issues)
- A try/except in a function does not by itself add loop depth

**missing_funcs (TEST-004)**
- ⚠️ **Pitfall (already encountered once)**: def lines always execute on import. Determine coverage by intersecting the function body range (`body[0].lineno ~ end_lineno`) with `executed_lines`. **Looking only at the def line wrongly marks every function as covered** → always check the body only
- An empty function (only `pass`) → treated as covered if the single body line executes
- No coverage.json → graceful skip (0 issues, no exception)

**coverage (TEST-001/002)**
- If `num_statements == 0`, measurement is impossible → leave metrics empty or None; never produce NaN such as 0/0
- No coverage.json → metrics=None, no issues (honesty principle)
- Line coverage ≥ 80% → no issues (metrics only)
- If there is no branch data, omit the `coverage_branch` key from metrics entirely (do not set it to null)

**edge_cases (TEST-003)**
- A function with no arguments → 0 issues
- If the LLM answers "no edge cases needed," do not create an issue
- Messages in heuristic mode must carry the `[heuristic]` prefix (to distinguish them visually from LLM results)

**memory_leak (PERF-003)**
- A `with open(...) as f:` block → 0 issues
- An assigned `fh = open(...)` → 0 issues (treated as the caller's responsibility)
- Appending to a local list/dict → 0 issues (released automatically when the function exits)
- If LLM confidence is < 0.7, discard the issue (false positive suppression)
- A temporary dict inside a function is not a leak (only globals are suspect)

> **Verification obligation**: PRD 5.4 is satisfied only when all of the negative cases above pass with 0 issues. Write a set of negative cases equivalent to `check_detectors.py` first, in the TDD Red stage of the new code.

---

## 6. Overall Workflow

```mermaid
flowchart TD
    IN["Receive input<br/>task_id · scan_id · pr_id · pr_diff · repo · developer"]
    S1["STEP 1 — Preparation<br/>shallow clone + checkout(commit_sha)"]
    S1B["STEP 1b — Docker sandbox<br/>measure with pytest --cov → coverage.json"]
    PD["parse_diff(pr_diff)<br/>= set of changed lines"]
    COV["coverage.measure()<br/>TEST-001 + metrics (runs first)"]

    subgraph GATHER["STEP 1.5 — asyncio.gather (tolerates partial failure)"]
        direction TB
        T4["missing_funcs · TEST-004"]
        N1["nplus1 · PERF-002"]
        CX["complexity · PERF-001"]
        EC["edge_cases · TEST-003 ☆opt-in"]
        ML["memory_leak · PERF-003 ☆opt-in"]
    end

    F["STEP 2 — Diff intersection filter<br/>only issues within the scope of changed functions"]
    AS["STEP 3 — Assembly<br/>2 AgentOutputs + summary"]
    ST["STEP 4 — Storage/tracing<br/>scan_issues · scan_summaries · agent_traces"]
    OUT["Output → Dev4 (2 JSON objects)"]

    IN --> S1 --> S1B --> PD
    S1B --> COV
    PD --> GATHER
    COV --> F
    GATHER --> F --> AS --> ST --> OUT
```

> **Note on execution order**: `coverage.measure()` runs before the gather (`missing_funcs` depends on coverage.json). Timing: coverage ≤ 15 seconds + gather ≤ 8 seconds = **≤ 23 seconds** (within the 30-second budget).

---

## 7. Visualization of the Detection Logic

### 7.1 The AST → LLM Principle (Detection Dog → Detective)

```mermaid
flowchart LR
    SRC["New hire's PR source"] --> AST["AST parsing<br/>(fact extraction)"]
    AST -->|"Candidates: nested loops, DB calls in loops, leak patterns"| LLM["LLM cross-validation<br/>(judgment, explanation, suggestions)"]
    LLM -->|"Pydantic structured output enforced"| ISS["Issue (severity, message, suggestion)"]
    LLM -.->|"Confidence below 0.7 → excluded/demoted"| DROP["False positive removed"]
```

### 7.2 N+1 Detection (PERF-002, Core of the Demo)

```mermaid
flowchart TD
    A["AST walk: for / while nodes"] --> B{"Calls to .query / .execute / .filter ...<br/>inside the loop body?"}
    B -->|Yes| C["N+1 candidate → Major (PERF-002)"]
    B -->|No| D["Pass"]
    C --> E["Record line · suggestion (joinedload/selectinload)"]
```

### 7.3 Diff Intersection Filter (Only the Parts the New Hire Changed)

```mermaid
flowchart TD
    I["Issue raised by a detector"] --> Q1{"file == '(전체)' ('all') or line == None?"}
    Q1 -->|Yes| KEEP["Keep (file-independent, e.g. coverage)"]
    Q1 -->|No| Q2{"Is the file in the diff?"}
    Q2 -->|No| DROP["Remove (legacy/unchanged file)"]
    Q2 -->|Yes| Q3{"Is the line a changed line or<br/>within the scope of a changed function (1 hop)?"}
    Q3 -->|Yes| KEEP
    Q3 -->|No| DROP
```

---

## 8. Input/Output Data Contract

### 8.1 Sequence (Dev1 → Dev3 → Dev4)

```mermaid
sequenceDiagram
    participant D1 as Dev1 orchestrator
    participant D3 as Dev3 (test_verification ∥ performance)
    participant DB as Shared DB (GCP Postgres)
    participant D4 as Dev4 evaluation

    D1->>DB: Create scan_executions row → scan_id
    D1->>D3: Dev3Input(task_id, scan_id, pr_id, pr_diff, repo, developer)
    D3->>D3: clone → Docker coverage → parallel detection → diff filter → assembly
    D3->>DB: scan_issues INSERT + scan_summaries UPSERT + agent_traces
    D3-->>D4: AgentOutput × 2 (test_verification, performance)
    D4->>DB: Collect the four agents' results by scan_id
```

### 8.2 Input (Dev1 → Dev3)
```json
{
  "task_id": "uuid-1234", "scan_id": 42, "pr_id": "PR-001",
  "pr_diff": "diff --git a/src/posts.py ...",
  "repo": { "clone_url": "https://github.com/team/proj.git",
            "commit_sha": "abc123", "language": "python",
            "test_command": "pytest --cov=src --cov-report=json" },
  "developer": { "id": "junior_dev_01", "skill_level": "junior",
                 "tech_stack": ["python","fastapi","postgresql"] }
}
```

### 8.3 Output (Dev3 → Dev4) — One per Agent, Two in Total
```json
{
  "task_id": "uuid-1234", "scan_id": 42, "pr_id": "PR-001",
  "agent": "test_verification",
  "issues": [
    { "severity": "Major", "file": "(전체)", "line": null,
      "message": "Test line coverage 20.0% < threshold of 80%.",
      "rule_id": "TEST-001", "suggestion": "Add tests." }
  ],
  "summary": { "critical": 0, "major": 1, "minor": 2 },
  "metrics": { "coverage_line": 0.20, "coverage_branch": 0.0, "coverage_func": 0.25 },
  "execution_ms": 1500
}
```

(Messages are generated in Korean; English shown here. `"(전체)"` means "(all)".)

| Field | Notes |
|------|------|
| `scan_id` / `pr_id` | For Dev4's DB join and for posting the GitHub comment (included in the output) |
| `metrics` | Populated only for `test_verification` (`null` for `performance`). **Decimals from 0 to 1**, keys: `coverage_line/branch/func` |
| `rule_id` | Testing = `TEST-xxx`, performance = `PERF-xxx` (security `SEC-xxx` belongs to Dev2) |

### 8.4 UI Presentation Guide — Issue Cards (FE Mapping)

Dev3 itself does not render screens; **it only produces the output JSON.** The FE/Dev4 PR viewer renders `issues[]` as **issue card components** according to the conventions below.

**Wireframe**

```
┌─ 🟧 Major  PERF-002   src/posts.py:7  [GitHub↗] ───────┐
│  N+1 query: DB calls are repeated inside a loop.        │
│  💡 Fetch outside the loop with joinedload()/selectinload() │
└─────────────────────────────────────────────────────────┘
┌─ 🟧 Major  TEST-001   (all) ───────────────────────────┐
│  Test line coverage 20.0% < threshold of 80%.           │
│  💡 Add tests to raise coverage to 80% or higher.       │
└─────────────────────────────────────────────────────────┘
┌─ 🟨 Minor  TEST-004   src/posts.py:4   [GitHub↗] ──────┐
│  No test execution recorded for function 'get_posts'.  │
│  💡 Add a unit test for get_posts().                    │
└─────────────────────────────────────────────────────────┘
```

**Field → UI mapping (props)**

| `issues[].field` | UI element | Display convention |
|---|---|---|
| `severity` | Color bar + icon | Critical = 🟥 red, **Major = 🟧 orange**, **Minor = 🟨 yellow** |
| `rule_id` | Badge (monospace) | `TEST-*` = blue tones, `PERF-*` = purple tones (visually distinct from Dev2's security `SEC-*`) |
| `file` + `line` | path:line number + GitHub link | `file == "(전체)"` or `line == null` → show "(all)" without a link |
| `message` | Card body | 1–2 lines |
| `suggestion` | 💡 expandable area | Hide the area entirely if the string is empty |
| `agent` (outside the card) | Group header | Split and sort into two sections: `test_verification` ↔ `performance` |

**Card grouping/sorting conventions**
1. Split into two sections by `agent`: **🧪 Test Verification** · **⚡ Performance Analysis**.
2. Sorting within each section: severity (Critical→Major→Minor) → rule_id → line, ascending.
3. **Show the summary in the header**: `summary.critical/major/minor` as small badges (e.g. `Major 1 · Minor 2`).

**State-specific display (optional)**
- On card hover, clicking `rule_id` deep-links to the internal guide (KMS search results) → follow-up integration with Dev1.
- If there is a `severity="Critical"` issue (which arises only from Dev2), show a "Senior review required" banner at the top of the card.

**All the FE implementation needs is the mapping above.** As long as Dev3 does not change the `issues[]`/`summary`/`metrics` schema, there is no impact on the UI.

---

## 9. Execution Sandbox (Docker)

Untrusted third-party code is not run directly on the host; it runs in an isolated container. (Shared with Dev2.)

```mermaid
flowchart TD
    A["Copy the cloned repo → ASCII temporary folder (mkdtemp)"] --> B{"requirements.txt /<br/>pyproject / setup.py present?"}
    B -->|"No"| C["--network none (full isolation)<br/>python -m pytest --cov"]
    B -->|"Yes"| D["--network bridge<br/>pip install && pytest"]
    C --> E["Collect coverage JSON via a stdout marker<br/>(the host writes work/coverage.json)"]
    D --> E
    E --> F["coverage.json + source → detector input"]
```

| Item | Policy |
|------|------|
| Isolation | `--network none` (no dependencies) · `--memory 512m` · timeout |
| Dependencies | When requirements/pyproject is detected, install with `--network bridge`, then run |
| Coverage collection | Windows + Docker bind-mount read issue → **passed via a stdout marker**, then written by the host |
| Command normalization | `pytest …` → `python -m pytest …` (cwd import) + `--cov-branch` |

---

## 10. Data Storage (Shared DB)

Dev3 does not create its own tables; it writes to tables shared with Dev2 using the same `scan_id`.

```mermaid
erDiagram
    scan_executions ||--o{ scan_issues : "scan_id"
    scan_executions ||--o{ scan_summaries : "scan_id"
    users ||--o{ scan_executions : "user_id"

    scan_executions {
        bigint id PK
        text task_id
        text pr_id
        uuid user_id FK
        int execution_ms
    }
    scan_issues {
        bigint id PK
        bigint scan_id FK
        text agent "test_verification|performance"
        text severity
        text rule_id
        text file
        int line
        text message
        text suggestion
    }
    scan_summaries {
        bigint id PK
        bigint scan_id FK
        text agent
        int critical
        int major
        int minor
        jsonb metrics "coverage_line/branch/func"
    }
```

| Table | Dev3 behavior | Notes |
|--------|-----------|------|
| `scan_executions` | **Not created** (Dev1 creates one row per PR) | Actual column `user_id uuid` (FK to users) |
| `scan_issues` | INSERT | The `agent` CHECK includes Dev3's values (applied) |
| `scan_summaries` | UPSERT `(scan_id, agent)` | **Ensured by Dev3 via `CREATE IF NOT EXISTS`** (does not currently exist in GCP) |
| `agent_traces` | INSERT (one summary row) | §12 |

---

## 11. Self-Verification and Safety Nets (No HITL — Completes Automatically)

> Dev3 is **not** LangGraph (HITL, conditional branching). Because it uses an `asyncio` parallel structure, it has a three-layer safety net that **corrects itself** within 30 seconds without human intervention.

```mermaid
flowchart TD
    subgraph L1["Layer 1 — Self-correction inside the detectors"]
        A["LLM output fails Pydantic validation → retry (≤2)"]
        B["AST↔LLM cross-validation → excluded if rejected"]
        C["Confidence below 0.7 → discarded or demoted to Minor"]
    end
    subgraph L2["Layer 2 — Pipeline safety net"]
        D["return_exceptions=True (survives even if one detector fails)"]
        E["asyncio.wait_for timeout per detector"]
        F["Coverage cannot be measured → honest report (no number manipulation)"]
        G["Failed detector → agent_traces.error_message (partial_fail)"]
    end
    subgraph L3["Layer 3 — Post-hoc self-evaluation"]
        H["Score recall and false_alarm on the label set"]
        I["False positive rate > 0.10 → prompt/rule improvement loop"]
    end
    L1 --> L2 --> L3
```

---

## 12. Observability (LangSmith + agent_traces)

| Tool | Role |
|------|------|
| **LangSmith** | Automatic collection of deep traces (LLM calls, tokens, tree) + eval datasets |
| **agent_traces** (Postgres) | One summary row (success rate, time) — no duplicate storage |

> **Measured constraints (GCP)**: `agent_traces.status` allows only `running/success/fail/review` → Dev3's `partial_fail` is **mapped to `success`** (the original is preserved in `error_message` + `output_summary.dev3_status`). `task_id` is of **type uuid** (non-uuid values become NULL and are preserved in output_summary), and because there is no dedicated `scan_id` column, it is **included in `output_summary`**.

---

## 13. Non-Functional Requirements

| Item | Requirement |
|------|----------|
| Latency | PR → comment in 60 seconds (four in parallel); 30-second budget for Dev3 alone |
| Isolation/security | Third-party code runs in Docker (`--network none`, memory/CPU limits, timeouts) |
| Honesty | No invented numbers when measurement is impossible (prevents hallucination) |
| Traceability | A `trace_id` for every run + LangSmith/agent_traces |
| Extensibility | Detectors share the `detect(repo_path, changed)->list[Issue]` signature → easy to add/replace |
| Configuration | Thresholds, timeouts and model names centralized in `config/settings.py` (no hard-coding) |
| Testing | Unit tests per detector + E2E for the verification layer (`eval.py`) |

### 13.1 Timeouts / Partial Failure

| Level | Limit | Handling |
|------|------|------|
| Entire agent | 30 seconds | If exceeded, Dev1 excludes the result |
| Individual detector | coverage 15s / each LLM call 8s | `asyncio.wait_for` |
| Docker | 120s + forced termination | Guards against infinite loops |
| Exceptions | `return_exceptions=True` | Empty result + `partial_fail` logged |

---

## 14. Configuration / Environment Variables

| Variable / setting | Default | Description |
|------|--------|------|
| `COVERAGE_THRESHOLD` | `0.80` | TEST-001 threshold |
| `COMPLEXITY_MINOR/MAJOR_DEPTH` | `2 / 3` | Nested loop depth |
| `DB_CALL_NAMES` | query·execute·filter… | DB calls used to identify N+1 |
| `AGENT/DOCKER/COV/LLM_TIMEOUT_S` | 30 / 120 / 15 / 8 | Timeouts |
| `LLM_MODEL` · `LLM_MAX_RETRY` · `LLM_CONFIDENCE_MIN` | gpt-4o-mini · 2 · 0.7 | LLM |
| `FALSE_ALARM_THRESHOLD` | `0.10` | Triggers the improvement loop |
| `POSTGRES_URL` | (required) | GCP Cloud SQL connection |
| `OPENAI/ANTHROPIC/GOOGLE_API_KEY` | (optional) | Enables the LLM detectors |
| `LANGCHAIN_API_KEY` · `LANGCHAIN_PROJECT` | (optional) | LangSmith |

---

## 15. Status of Unit and Integration Verification (Implementation and Verification Only — Production Loading Is Separate)

> The following are unit/integration verifications **based on fixtures and rollbacks**. "PASS" means "the implemented path works correctly"; **real PR loading, live integration and the LLM path are still outside the scope of verification** (see §16).

| Verification script | Scope | Result (fixture/rollback) |
|------|------|------|
| `main.py` → `validation/eval.py` | Consistency with the 5 golden issues (recall 1.0 / false_alarm 0.0) | 🟢 PASS |
| `prepare/sandbox.py` | pytest measured in a Docker container (fixture 20% · repo with dependencies 93.1%) | 🟢 PASS |
| `validation/verify_db.py` | Loading of GCP scan_issues/summaries (transaction + rollback) | 🟢 PASS |
| `validation/verify_e2e.py` | Clone-less Docker → detection → GCP integration | 🟢 PASS |
| `validation/verify_trace.py` | agent_traces logging to GCP (status mapping, uuid) | 🟢 PASS |

→ **What "PASS" means**: it proves only that the code paths run without obstruction. Real PRs, real loading and the LLM are covered in M4–M6.

---

## 16. Milestones / Roadmap — "Implemented ≠ Done"

> M1–M3 are complete **only through implementation and unit verification** (based on fixtures and rollbacks). Real loading and live integration are completed in M4–M6. In other words, **the current stage is "everything has been built, and it needs adjustment as it is connected to the production environment."**

| Stage | Goal | Status |
|------|------|------|
| M1 | Golden detectors (N+1, complexity, coverage, missing functions) + pipeline | 🟢 Implemented and verified |
| M2 | Coverage measured in Docker + GitHub clone + automatic dependency installation | 🟢 Implemented and verified |
| M3 | GCP loading (persist_pg) + agent_traces logging + three metrics | 🟢 Implemented, verified with rollback (no real commit) |
| M4 | Permanent creation of `scan_summaries` by the team → one real commit | ⏳ Awaiting team agreement |
| M5 | LLM connection (edge_cases, complexity Big O, memory_leak) + LangSmith harness | ⏳ API key needed |
| M6 | Live E2E integration with Dev1 and Dev4 (real PR → comment posted) | ⏳ Planned |

---

## 17. Out of Scope (MVP)

- F-PERF-04 bottleneck profiling (runtime measurement) — next version
- Analysis of multilingual/non-Python repositories — next version
- Making verdicts itself (= Dev4's area) · writing GitHub comments (= Dev4)
- Ownership of the long-term accumulated mistake pattern table (`mistake_patterns`) — Dev5
- Document pipeline/HITL (= Dev1/KMS area)

---

## 18. Extensibility — Future Branches (Not to Be Blocked When Writing Code)

> The PRD MVP stays narrow, but the branches below can be extended easily in the future thanks to **a unified module signature (`detect(repo_path, changed) -> list[Issue]`) + separated infrastructure (sandbox/LLM/DB adapters)**. When writing new code, **avoid decisions that block these branches**.

| Branch | What it means | Entry cost |
|---|---|---|
| **Language expansion** (JS, TS, Java) | The detector signature is language-agnostic. The same pipeline can be reused by adding only a per-language AST adapter | Medium |
| **Additional detectors** | Beyond the six, add race conditions, dead code, dependency staleness, deprecated APIs, etc. with the same signature | Low |
| **Severity weighting per new hire** | Read Dev5's `mistake_patterns` and weight repeated mistakes → adjust the intensity of personalized feedback | Low |
| **IDE plugin** | Local analysis in VS Code/JetBrains before opening a PR (early detection) | Medium |
| **Direct CI/CD integration** | A standalone GitHub Actions mode (even without the Dev1 webhook) | Low |
| **Time-series dashboard** | Accumulate `scan_summaries` → graphs of team and individual coverage/Major trends | Medium |
| **Self-learning loop** | Compare Dev3's output with senior engineers' verdicts using LangSmith Eval → adjust detection thresholds automatically | Medium–high |
| **Comparison across PRs** | Cumulative analysis of a series of PRs → progress tracking such as "this new hire went from 7 N+1 issues to 1" | Low |

### 18.1 Four Coding Principles That Keep These Branches Open

1. **Detectors do not break the `detect(repo_path, changed) -> list[Issue]` signature** — so that adding a new detector takes no more than writing one module.
2. **Isolate the language/execution environment behind adapters** — so that `sandbox.py` becomes a "sandbox adapter interface" rather than "Python-only."
3. **Receive personalization information (skill_level, previous_pr_issues) through `Dev3Context` and pass it along** — keeps hooks for weighting and intensity adjustment open in advance.
4. **Make every output joinable by `scan_id`** — so that time series and multi-PR comparisons take a single line of SQL.

---

*Dev3 PRD v1.0 · Basis: `DEV3_TECH_SPEC.md` · Written against the verified implementation*

---

<!-- Korean original below -->

# 테스트 검증 + 성능 분석 모듈 (Dev3) — PRD

**버전**: v1.0
**작성일**: 2026-05-28
**담당**: Dev3
**상태**: MVP 구현 중 (핵심 파이프라인 · Docker 실측 · GCP 적재 · 트레이싱 검증 완료)
**근거 문서**: `DEV3_TECH_SPEC.md`(구현 설계서) · 마스터 `PRD_조직지식관리_온보딩_플랫폼.md`

> 본 PRD는 Dev3 모듈에 한정한다. REST 서비스가 아니라 **오케스트레이터(Dev1)가 호출하는 분석 에이전트**이므로, "API 엔드포인트" 대신 **에이전트 간 데이터 계약**과 **탐지 로직·워크플로우 시각화**를 중심으로 기술한다.

---

## 1. 제품 개요

### 1.1 한 줄 정의
신입 개발자의 PR 코드를 받아 **테스트 충분성**과 **성능 문제**를 자동 분석하고, 표준 이슈 JSON을 생성해 평가 에이전트(Dev4)에 넘기는 **병렬 분석 에이전트**.

### 1.2 배경과 문제
- 시니어가 신입 PR 리뷰에 하루 1~2시간 소비, 같은 실수(N+1, 테스트 누락)를 반복 피드백.
- 테스트 커버리지·성능 안티패턴은 사람이 매번 눈으로 잡기 어렵고 누락됨.
- LLM에 코드를 통째로 던지면 엉뚱한 곳을 지적(환각)하고 비용만 낭비.

### 1.3 Dev3의 정체성
> Dev3는 **"리뷰 의견을 쓰는 사람"이 아니라 "리뷰 근거(테스트·성능 데이터)를 만드는 사람"**.

- 합격/불합격(verdict) 판정은 **Dev4**의 몫. Dev3는 **이슈 사실(issue)만** 생성한다.
- 보안·컨벤션·정적분석은 **Dev2**의 몫. Dev3는 **테스트·성능만** 담당한다.
- 데모 핵심 시나리오 = **N+1 쿼리 감지(F-PERF-02, P0)**.

### 1.4 목표 및 성공 지표 (초기 목표값 · 라벨 셋 실측 후 조정)

> 아래 수치는 **초기 목표값**이다. 라벨 셋이 더 쌓이면 실측 결과에 맞춰 재조정한다. 근거가 마스터 PRD/설계인 항목은 "확정", 제안값인 항목은 "잠정"으로 표기.

| 목표 | 측정 지표 | 목표값 | 근거 |
|------|-----------|--------|------|
| 탐지 정확도 | recall (정답 이슈 중 검출 비율, 라벨 셋) | ≥ 0.9 | 잠정 (라벨셋 확보 후 확정) |
| 오탐 억제 | false_alarm_rate (출력 중 오탐 비율) | ≤ 0.10 | 확정 (DESIGN `FALSE_ALARM_THRESHOLD`) |
| 커버리지 측정 정확도 | 측정 % vs 정답 % 오차 | ≤ ±3%p | 잠정 (pytest-cov 실측이라 실제 오차 ≈ 0 예상) |
| 분석 레이턴시 | PR 수신 → 결과 반환 (Dev3 단독) | ≤ 30초 | 확정 (마스터 PRD 비기능) |
| 부분 실패 내성 | 탐지기 1개 죽어도 나머지 결과 반환 | 100% | 확정 (설계 원칙 `return_exceptions=True`) |

### 1.5 Dev3가 다른 Dev와 다른 점 — 특이점 (왜 Dev3가 특별한가)

| 차이 포인트 | Dev3의 특수성 | 왜 중요한가 |
|---|---|---|
| **실행 기반 측정** | 다른 Dev는 정적분석·문서·판정뿐. **Dev3만 신입 코드를 실제 Docker에서 돌려 커버리지를 측정** | 측정 없이 추정만 하면 환각·오판 위험 |
| **AST + LLM 분업** | 사실(AST: 루프·호출 위치) vs 판단(LLM: 빅오·엣지·누수)을 엄격히 분리 | 정확도·비용·환각 동시 해결 |
| **사람 개입 0 (HITL 없음)** | Dev1·Dev4는 사람 검토 단계 있음. Dev3는 30초 안에 **자기검증 3층으로 자동 완결** | 신입이 즉시 피드백 받는 유일한 경로 |
| **부분 실패 허용** | 6 탐지기 독립 병렬, 하나 죽어도 나머지 살림 (`return_exceptions=True`) | LLM 불안정·인프라 장애에 강함 |
| **신입 학습 데이터 원천** | Dev3의 `metrics`(커버리지·Major 추이)가 **Dev5 성장그래프·커리큘럼 진급 기준**의 직접 원천 | Dev3가 정확해야 학습 시스템 전체가 정확 |
| **데모 핵심 시나리오** | N+1 자동 감지(PERF-002) — 발표 임팩트 가장 큰 부분이 Dev3 | 프로젝트 성패의 가시적 지표 |

→ **한 줄로**: Dev3는 *"PR을 진짜로 돌려보고 측정하는 유일한 에이전트"*. 다른 Dev들이 정적·문서·판정에 머무는 동안, Dev3만 격리 컨테이너에서 진짜 코드를 돈다.

---

## 2. 파이프라인에서의 위치

```mermaid
flowchart LR
    PR["신입 GitHub PR 제출"] --> D1
    subgraph ORC["Dev1 오케스트레이터"]
        D1["Webhook 수신 · 의도분류 · KMS 검색<br/>scan_executions 행 생성 → scan_id 발급"]
    end
    D1 -->|"task_id·scan_id·pr_diff·repo·developer"| PAR
    subgraph PAR["4개 분석 에이전트 (asyncio.gather · 60초 예산)"]
        direction TB
        D2A["Dev2 정적분석"]
        D2B["Dev2 보안스캔"]
        D3A["Dev3 테스트검증 ★"]
        D3B["Dev3 성능분석 ★"]
    end
    PAR -->|"AgentOutput 4개 (scan_id 공유)"| D4
    D4["Dev4 평가<br/>LGTM / 재작업 / 에스컬레이션"] --> OUT["GitHub 코멘트 · Slack · Dev5 피드백루프"]

    style D3A fill:#cde,stroke:#369,stroke-width:2px
    style D3B fill:#cde,stroke:#369,stroke-width:2px
```

| 상대 | 방향 | 주고받는 것 |
|------|------|------------|
| **Dev1** | 입력 ← | `task_id`, `scan_id`, `pr_id`, `pr_diff`, `repo{clone_url,commit_sha,test_command}`, `developer` |
| **Dev2** | 공유 | 동일 `scan_id`로 같은 DB 테이블에 기록 · Docker 샌드박스 공동 사용 |
| **Dev4** | 출력 → | `AgentOutput` 2개(`test_verification`, `performance`) JSON |
| **Dev5** | 간접 | Dev3의 `scan_issues`를 집계 → `mistake_patterns` → Dev1이 다음 PR에 맥락 제공 |

---

## 3. 핵심 설계 원칙

```mermaid
flowchart TD
    subgraph P1["① AST = 사실 / LLM = 판단"]
        A1["AST로 구조(루프·함수·호출) 정확 추출"] --> A2["LLM은 판단·설명·제안만"]
        A2 --> A3["측정 가능한 건 도구로<br/>(환각 방지)"]
    end
    subgraph P2["② 부분 실패 허용"]
        B1["탐지기 6개 독립 병렬"] --> B2["하나 죽어도 빈 결과로 대체<br/>나머지는 Dev4로 전달"]
    end
    subgraph P3["③ diff 교집합"]
        C1["프로젝트 전체 검사"] --> C2["신입이 바꾼 함수 범위만 지적<br/>(레거시 제외)"]
    end
    subgraph P4["④ 정직성"]
        D1["측정 불가 시 숫자 지어내지 않음"] --> D2["'측정 불가' 정직 보고"]
    end
```

1. **AST = 사실 추출 / LLM = 판단·설명.** 커버리지·N+1 위치·중첩 루프는 정답이 정해진 사실 → 도구로. 엣지케이스 추론·빅오 확정은 LLM으로.
2. **부분 실패 허용.** `asyncio.gather(return_exceptions=True)` — 한 탐지기 타임아웃/예외에도 나머지 생존.
3. **diff 교집합.** 실행 범위 = 레포 전체(커버리지 필수), 지적 범위 = 바뀐 함수 + 1-hop.
4. **정직성.** deps 설치 실패 등으로 측정 불가 시 숫자를 지어내지 않고 "측정 불가" 보고.

---

## 4. 사용자 스토리

### P0 — 필수 (MVP)
```
US-DEV3-01: 신입이 PR을 올리면 30초 내에 테스트 커버리지(라인 80% 기준)와
            N+1 쿼리 여부가 자동 분석되어 이슈로 보고된다.
US-DEV3-02: Dev4가 scan_id 하나로 Dev3의 테스트/성능 결과를 한 번에 취합할 수 있다.
US-DEV3-03: 신입이 '바꾼 부분'에 대해서만 지적받고, 레거시 코드 이슈로 떠넘겨지지 않는다.
US-DEV3-04: 탐지기 하나가 실패해도 나머지 분석 결과는 정상 전달된다(부분 실패 허용).
```

### P1 — 다음 단계
```
US-DEV3-05: 테스트가 없는 함수와 빠진 엣지케이스(null·0·음수·경계)를 제안받는다.
US-DEV3-06: O(n²) 이상 복잡도·메모리 누수 의심 지점을 개선안과 함께 받는다.
US-DEV3-07: 검증 층이 오탐률·커버리지 정확도를 자동 채점해 품질을 추적한다.
```

---

## 5. 기능 요구사항

### 5.1 테스트 검증 (F-TEST)

| ID | 요구사항 | 우선순위 | 모듈 | 방법 | severity / rule_id |
|----|----------|:---:|------|------|------|
| F-TEST-01 | 커버리지 측정 (라인/브랜치/함수) | **P0** | `coverage.py` | Docker `pytest --cov` → coverage.json | metrics |
| F-TEST-02 | 커버리지 < 80% Major | **P0** | `coverage.py` | 라인 < 0.80 | Major / `TEST-001` |
| F-TEST-03 | 엣지케이스 누락 탐지 | P1 | `edge_cases.py` | LLM 구조화 출력 | Minor / `TEST-003` |
| F-TEST-04 | 테스트 누락 함수 제안 | P1 | `missing_funcs.py` | AST 함수 ∖ 실행 함수 | Minor / `TEST-004` |

### 5.2 성능 분석 (F-PERF)

| ID | 요구사항 | 우선순위 | 모듈 | 방법 | severity / rule_id |
|----|----------|:---:|------|------|------|
| F-PERF-01 | 시간복잡도 추정 (O(n²)↑) | P1 | `complexity.py` | AST 중첩루프 + LLM 빅오 확정 | O(n²)Minor·O(n³)↑Major / `PERF-001` |
| F-PERF-02 | N+1 쿼리 감지 | **P0** | `nplus1.py` | AST: 루프 본문 내 DB 호출 | Major / `PERF-002` |
| F-PERF-03 | 메모리 누수 패턴 | P1 | `memory_leak.py` | AST 누수패턴 + LLM 검토 | Minor / `PERF-003` |
| F-PERF-04 | 병목 탐지·최적화 제안 | P2 | (차기 버전) | — | — |

### 5.3 검증 (채점기 검사)

| ID | 요구사항 | 우선순위 | 모듈 |
|----|----------|:---:|------|
| F-VAL-01 | 커버리지 측정 정확도 검증 | P1 | `validation/eval.py` |
| F-VAL-02 | 성능 분석 false alarm(오탐) 추적 | P1 | `validation/eval.py` |

> **severity 매핑 요약**: 커버리지<80%→Major(TEST-001), N+1→Major(PERF-002), O(n²)→Minor·O(n³)↑→Major(PERF-001), 엣지/누락함수/메모리누수→Minor. Critical은 Dev3 영역에 거의 없음(보안=Dev2).

### 5.4 탐지기별 부정 케이스 — "잡으면 안 되는 것" (TDD Red 테스트 작성용)

> 각 탐지기는 **긍정 케이스(잡아야 함)뿐 아니라 부정 케이스(잡으면 안 됨)** 도 통과해야 한다. 아래는 TDD 시 반드시 포함할 부정 케이스 + 실측에서 발견된 함정.

**nplus1 (PERF-002)**
- 루프 밖 단일 DB 호출 → 0 issue
- `self.query()` 같은 자기참조 메서드(예: 테스트 클래스의 `query()` 메서드)에 대해선 잡지 않음
- ⚠️ **실측 발견(어제 icecream에서 6건 오탐)**: `.get/.all/.first/.count`는 일반 메서드 이름과 충돌. `DB_CALL_NAMES`를 **`{query, execute, filter, fetchone, fetchall, scalar}` 로 좁혀** 시작. 더 정밀하게 가려면 호출 대상 컨텍스트(`.session/.db/.cursor/.engine`)로 제약 추가
- 단순 반복문 + 산술/문자열 조작만 → 0 issue

**complexity (PERF-001)**
- 단일 루프 (O(n)) → 0 issue
- 비중첩 인접 루프 두 개 → 0 issue
- list/dict comprehension `[f(x) for x in xs]` → 단일 루프로 간주(0 issue)
- 함수 안에 try/except가 있더라도 그 자체로 루프 깊이 안 됨

**missing_funcs (TEST-004)**
- ⚠️ **함정(이미 한 번 당함)**: def 줄은 import 시 항상 실행됨. 함수 본문 범위(`body[0].lineno ~ end_lineno`)와 `executed_lines` 교집합으로 판정. **def 줄만 보면 모든 함수가 covered로 잘못 잡힘** → 반드시 본문만 확인
- 빈 함수(`pass`만) → 본문 1줄 실행 시 covered로 인정
- coverage.json 없으면 graceful skip (0 issue, 예외 X)

**coverage (TEST-001/002)**
- `num_statements == 0`이면 측정 불가 → metrics 비우거나 None, 절대 0/0 같은 NaN 산출 금지
- coverage.json 없음 → metrics=None, 이슈 없음 (정직성 원칙)
- 라인 ≥ 80%면 이슈 없음 (메트릭만 남김)
- branch 데이터 없으면 `coverage_branch` 키 자체를 metrics에서 제외 (null로 두지 말 것)

**edge_cases (TEST-003)**
- 무인자 함수 → 0 issue
- LLM이 "필요한 엣지 없음" 답하면 이슈 안 만들기
- 휴리스틱 모드 메시지엔 반드시 `[heuristic]` 접두사 (LLM 결과와 시각 구분)

**memory_leak (PERF-003)**
- `with open(...) as f:` 블록 → 0 issue
- 대입된 `fh = open(...)` → 0 issue (호출측 책임으로 간주)
- 로컬 변수 list/dict append → 0 issue (함수 종료 시 자동 해제)
- LLM 확신 < 0.7이면 이슈 버리기 (오탐 억제)
- 함수 내부 임시 dict는 누수 아님 (전역만 의심)

> **검증 의무**: 위 부정 케이스가 모두 0 issue로 통과해야 PRD 5.4 합격. `check_detectors.py`와 동등한 부정 케이스 묶음을 새 코드의 TDD Red 단계에서 먼저 작성한다.

---

## 6. 전체 워크플로우

```mermaid
flowchart TD
    IN["입력 수신<br/>task_id · scan_id · pr_id · pr_diff · repo · developer"]
    S1["STEP 1 — 준비<br/>shallow clone + checkout(commit_sha)"]
    S1B["STEP 1b — Docker 샌드박스<br/>pytest --cov 실측 → coverage.json"]
    PD["parse_diff(pr_diff)<br/>= 바뀐 줄 집합"]
    COV["coverage.measure()<br/>TEST-001 + metrics (선행)"]

    subgraph GATHER["STEP 1.5 — asyncio.gather (부분 실패 허용)"]
        direction TB
        T4["missing_funcs · TEST-004"]
        N1["nplus1 · PERF-002"]
        CX["complexity · PERF-001"]
        EC["edge_cases · TEST-003 ☆opt-in"]
        ML["memory_leak · PERF-003 ☆opt-in"]
    end

    F["STEP 2 — diff 교집합 필터<br/>바뀐 함수 범위 이슈만"]
    AS["STEP 3 — 조립<br/>AgentOutput 2개 + summary"]
    ST["STEP 4 — 저장/추적<br/>scan_issues · scan_summaries · agent_traces"]
    OUT["출력 → Dev4 (JSON 2개)"]

    IN --> S1 --> S1B --> PD
    S1B --> COV
    PD --> GATHER
    COV --> F
    GATHER --> F --> AS --> ST --> OUT
```

> **실행 순서 주의**: `coverage.measure()`는 gather 전에 선행한다(`missing_funcs`가 coverage.json에 의존). 타이밍: coverage ≤15초 + gather ≤8초 = **≤23초** (30초 예산 이내).

---

## 7. 탐지 로직 시각화

### 7.1 AST → LLM 원리 (탐지견 → 형사)

```mermaid
flowchart LR
    SRC["신입 PR 소스"] --> AST["AST 파싱<br/>(사실 추출)"]
    AST -->|"중첩루프·루프내 DB호출·누수패턴 후보"| LLM["LLM 교차검증<br/>(판단·설명·제안)"]
    LLM -->|"Pydantic 구조화 출력 강제"| ISS["Issue (severity·message·suggestion)"]
    LLM -.->|"확신 0.7 미만 → 제외/강등"| DROP["오탐 제거"]
```

### 7.2 N+1 감지 (PERF-002, 데모 핵심)

```mermaid
flowchart TD
    A["AST walk: for / while 노드"] --> B{"루프 본문 안에<br/>.query / .execute / .filter ... 호출?"}
    B -->|예| C["N+1 후보 → Major (PERF-002)"]
    B -->|아니오| D["통과"]
    C --> E["line · suggestion(joinedload/selectinload) 기록"]
```

### 7.3 diff 교집합 필터 (신입이 바꾼 부분만)

```mermaid
flowchart TD
    I["탐지기가 낸 이슈"] --> Q1{"file == '(전체)' 또는 line == None?"}
    Q1 -->|예| KEEP["유지 (커버리지 등 파일무관)"]
    Q1 -->|아니오| Q2{"file이 diff에 있나?"}
    Q2 -->|아니오| DROP["제거 (레거시·미변경 파일)"]
    Q2 -->|예| Q3{"line이 바뀐 줄 또는<br/>바뀐 함수 범위(1-hop) 안?"}
    Q3 -->|예| KEEP
    Q3 -->|아니오| DROP
```

---

## 8. 입출력 데이터 계약

### 8.1 시퀀스 (Dev1 → Dev3 → Dev4)

```mermaid
sequenceDiagram
    participant D1 as Dev1 오케스트레이터
    participant D3 as Dev3 (test_verification ∥ performance)
    participant DB as 공유 DB (GCP Postgres)
    participant D4 as Dev4 평가

    D1->>DB: scan_executions 행 생성 → scan_id
    D1->>D3: Dev3Input(task_id, scan_id, pr_id, pr_diff, repo, developer)
    D3->>D3: clone → Docker 커버리지 → 병렬탐지 → diff필터 → 조립
    D3->>DB: scan_issues INSERT + scan_summaries UPSERT + agent_traces
    D3-->>D4: AgentOutput × 2 (test_verification, performance)
    D4->>DB: scan_id로 4개 에이전트 결과 취합
```

### 8.2 입력 (Dev1 → Dev3)
```json
{
  "task_id": "uuid-1234", "scan_id": 42, "pr_id": "PR-001",
  "pr_diff": "diff --git a/src/posts.py ...",
  "repo": { "clone_url": "https://github.com/team/proj.git",
            "commit_sha": "abc123", "language": "python",
            "test_command": "pytest --cov=src --cov-report=json" },
  "developer": { "id": "junior_dev_01", "skill_level": "junior",
                 "tech_stack": ["python","fastapi","postgresql"] }
}
```

### 8.3 출력 (Dev3 → Dev4) — agent별 1개씩, 총 2개
```json
{
  "task_id": "uuid-1234", "scan_id": 42, "pr_id": "PR-001",
  "agent": "test_verification",
  "issues": [
    { "severity": "Major", "file": "(전체)", "line": null,
      "message": "테스트 라인 커버리지 20.0% < 기준 80%.",
      "rule_id": "TEST-001", "suggestion": "테스트를 추가하세요." }
  ],
  "summary": { "critical": 0, "major": 1, "minor": 2 },
  "metrics": { "coverage_line": 0.20, "coverage_branch": 0.0, "coverage_func": 0.25 },
  "execution_ms": 1500
}
```

| 필드 | 비고 |
|------|------|
| `scan_id` / `pr_id` | Dev4의 DB join · GitHub 코멘트 등록용 (출력에 동봉) |
| `metrics` | `test_verification`만 채움 (`performance`는 `null`). **0~1 소수**, 키: `coverage_line/branch/func` |
| `rule_id` | 테스트 = `TEST-xxx`, 성능 = `PERF-xxx` (보안 `SEC-xxx`는 Dev2) |

### 8.4 UI 표현 가이드 — 이슈 카드 (FE 매핑)

Dev3 자체는 화면을 그리지 않고 **출력 JSON만 만든다.** FE/Dev4 PR 뷰어가 아래 규약대로 `issues[]`를 **이슈 카드 컴포넌트**로 렌더링한다.

**와이어프레임**

```
┌─ 🟧 Major  PERF-002   src/posts.py:7  [GitHub↗] ───────┐
│  N+1 쿼리: 루프 안에서 DB 호출이 반복됩니다.            │
│  💡 joinedload()/selectinload() 등으로 루프 밖에서 조회 │
└─────────────────────────────────────────────────────────┘
┌─ 🟧 Major  TEST-001   (전체) ──────────────────────────┐
│  테스트 라인 커버리지 20.0% < 기준 80%.                 │
│  💡 테스트를 추가해 커버리지를 80% 이상으로 올리세요.   │
└─────────────────────────────────────────────────────────┘
┌─ 🟨 Minor  TEST-004   src/posts.py:4   [GitHub↗] ──────┐
│  함수 'get_posts'에 대한 테스트 실행 흔적이 없습니다.   │
│  💡 get_posts()에 대한 단위 테스트를 추가하세요.        │
└─────────────────────────────────────────────────────────┘
```

**필드 → UI 매핑 (props)**

| `issues[].필드` | UI 요소 | 표시 규약 |
|---|---|---|
| `severity` | 색상 막대 + 아이콘 | Critical = 🟥 빨강, **Major = 🟧 주황**, **Minor = 🟨 노랑** |
| `rule_id` | 뱃지 (모노스페이스) | `TEST-*` = 파랑 계열, `PERF-*` = 보라 계열 (보안 `SEC-*` Dev2와 시각 구분) |
| `file` + `line` | 경로:줄번호 + GitHub 링크 | `file == "(전체)"` 또는 `line == null` → 링크 없이 "(전체)" 표시 |
| `message` | 카드 본문 | 1~2줄 |
| `suggestion` | 💡 펼침 영역 | 빈 문자열이면 영역 자체 숨김 |
| `agent` (카드 외부) | 그룹 헤더 | `test_verification` ↔ `performance` 두 섹션으로 분리 정렬 |

**카드 그룹/정렬 규약**
1. `agent`로 2개 섹션 분리: **🧪 Test Verification** · **⚡ Performance Analysis**.
2. 각 섹션 내부 정렬: severity(Critical→Major→Minor) → rule_id → line 오름차순.
3. **헤더에 summary 표시**: `summary.critical/major/minor`를 작은 배지로(예: `Major 1 · Minor 2`).

**상태별 표시 (선택)**
- 카드 hover 시 `rule_id` 클릭하면 사내 가이드(KMS 검색 결과)로 딥링크 → Dev1과의 후속 연계.
- `severity="Critical"`(Dev2에서만 발생)이 있으면 카드 상단에 "시니어 검토 필요" 알림 띠.

**FE 구현 시 필요한 것 = 위 매핑 1개.** Dev3는 `issues[]`/`summary`/`metrics` 스키마를 변경하지 않는 한 UI에 영향이 없다.

---

## 9. 실행 샌드박스 (Docker)

신뢰 못 하는 남의 코드를 호스트에 직접 돌리지 않고 격리 컨테이너에서 실행한다. (Dev2와 공용)

```mermaid
flowchart TD
    A["clone된 레포 → ASCII 임시폴더 복사 (mkdtemp)"] --> B{"requirements.txt /<br/>pyproject / setup.py 있나?"}
    B -->|"없음"| C["--network none (완전 격리)<br/>python -m pytest --cov"]
    B -->|"있음"| D["--network bridge<br/>pip install && pytest"]
    C --> E["coverage json → stdout 마커로 회수<br/>(호스트가 work/coverage.json 기록)"]
    D --> E
    E --> F["coverage.json + 소스 → 탐지기 입력"]
```

| 항목 | 정책 |
|------|------|
| 격리 | `--network none`(무의존) · `--memory 512m` · 타임아웃 |
| 의존성 | requirements/pyproject 감지 시 `--network bridge`로 설치 후 실행 |
| 커버리지 회수 | Windows+Docker bind-mount 읽기 이슈 → **stdout 마커로 전달** 후 호스트가 기록 |
| 명령 정규화 | `pytest …` → `python -m pytest …`(cwd import) + `--cov-branch` |

---

## 10. 데이터 저장 (공유 DB)

Dev3는 자체 테이블을 만들지 않고 Dev2와 공유 테이블을 같은 `scan_id`로 쓴다.

```mermaid
erDiagram
    scan_executions ||--o{ scan_issues : "scan_id"
    scan_executions ||--o{ scan_summaries : "scan_id"
    users ||--o{ scan_executions : "user_id"

    scan_executions {
        bigint id PK
        text task_id
        text pr_id
        uuid user_id FK
        int execution_ms
    }
    scan_issues {
        bigint id PK
        bigint scan_id FK
        text agent "test_verification|performance"
        text severity
        text rule_id
        text file
        int line
        text message
        text suggestion
    }
    scan_summaries {
        bigint id PK
        bigint scan_id FK
        text agent
        int critical
        int major
        int minor
        jsonb metrics "coverage_line/branch/func"
    }
```

| 테이블 | Dev3 동작 | 비고 |
|--------|-----------|------|
| `scan_executions` | **생성 안 함** (Dev1이 PR당 1행) | 실제 컬럼 `user_id uuid`(FK users) |
| `scan_issues` | INSERT | `agent` CHECK에 Dev3 값 포함(적용 완료) |
| `scan_summaries` | UPSERT `(scan_id, agent)` | **Dev3가 `CREATE IF NOT EXISTS`로 보장** (현재 GCP에 미존재) |
| `agent_traces` | INSERT (요약 1행) | §12 |

---

## 11. 자기검증 · 안전망 (HITL 없음 — 자동 완결)

> Dev3는 LangGraph(HITL·조건분기)가 **아니다.** `asyncio` 병렬 구조라 사람 개입 없이 30초 안에 **스스로 교정**하는 3층 안전망을 둔다.

```mermaid
flowchart TD
    subgraph L1["Layer 1 — 탐지기 내부 자기교정"]
        A["LLM 출력 Pydantic 검증 실패 → 재시도(≤2)"]
        B["AST↔LLM 교차검증 → 부정 시 제외"]
        C["confidence 0.7 미만 → 버리거나 Minor 강등"]
    end
    subgraph L2["Layer 2 — 파이프라인 안전망"]
        D["return_exceptions=True (한 탐지기 죽어도 생존)"]
        E["탐지기별 asyncio.wait_for 타임아웃"]
        F["커버리지 측정불가 → 정직 보고(숫자 조작 금지)"]
        G["죽은 탐지기 → agent_traces.error_message(partial_fail)"]
    end
    subgraph L3["Layer 3 — 사후 자기평가"]
        H["라벨 셋으로 recall · false_alarm 채점"]
        I["오탐률 > 0.10 → 프롬프트/룰 개선 루프"]
    end
    L1 --> L2 --> L3
```

---

## 12. 관찰 가능성 (LangSmith + agent_traces)

| 도구 | 역할 |
|------|------|
| **LangSmith** | 깊은 추적(LLM 호출·토큰·트리) 자동 수집 + Eval 데이터셋 |
| **agent_traces** (Postgres) | 요약 1행(성공률·시간) — 중복 저장 금지 |

> **실측 제약 (GCP)**: `agent_traces.status`는 `running/success/fail/review`만 허용 → Dev3의 `partial_fail`은 **`success`로 매핑**(원본은 `error_message` + `output_summary.dev3_status`에 보존). `task_id`는 **uuid 타입**(비-uuid는 NULL + output_summary 보존), `scan_id` 전용 컬럼이 없어 **`output_summary`에 동봉**.

---

## 13. 비기능 요구사항

| 항목 | 요구사항 |
|------|----------|
| 레이턴시 | PR→코멘트 60초(4개 병렬), Dev3 단독 30초 예산 |
| 격리/보안 | 남의 코드는 Docker(`--network none`·메모리/CPU 상한·타임아웃) |
| 정직성 | 측정 불가 시 숫자 지어내지 않음(환각 방지) |
| 추적성 | 모든 실행 `trace_id` + LangSmith/agent_traces |
| 확장성 | 탐지기 = `detect(repo_path, changed)->list[Issue]` 시그니처 통일 → 추가/교체 용이 |
| 설정 | 임계값·타임아웃·모델명은 `config/settings.py` 일원화(하드코딩 금지) |
| 테스트 | 각 탐지기 단위 + 검증층 E2E(`eval.py`) |

### 13.1 타임아웃 / 부분 실패

| 레벨 | 한계 | 처리 |
|------|------|------|
| 전체 에이전트 | 30초 | 초과 시 Dev1이 결과 제외 |
| 탐지기 개별 | coverage 15s / LLM 각 8s | `asyncio.wait_for` |
| Docker | 120s + 강제 종료 | 무한 루프 방어 |
| 예외 | `return_exceptions=True` | 빈 결과 + `partial_fail` 로깅 |

---

## 14. 설정 / 환경변수

| 변수 / 설정 | 기본값 | 설명 |
|------|--------|------|
| `COVERAGE_THRESHOLD` | `0.80` | TEST-001 임계 |
| `COMPLEXITY_MINOR/MAJOR_DEPTH` | `2 / 3` | 중첩 루프 깊이 |
| `DB_CALL_NAMES` | query·execute·filter… | N+1 판별 DB 호출 |
| `AGENT/DOCKER/COV/LLM_TIMEOUT_S` | 30 / 120 / 15 / 8 | 타임아웃 |
| `LLM_MODEL` · `LLM_MAX_RETRY` · `LLM_CONFIDENCE_MIN` | gpt-4o-mini · 2 · 0.7 | LLM |
| `FALSE_ALARM_THRESHOLD` | `0.10` | 개선 루프 트리거 |
| `POSTGRES_URL` | (필수) | GCP Cloud SQL 연결 |
| `OPENAI/ANTHROPIC/GOOGLE_API_KEY` | (선택) | LLM 탐지기 활성 |
| `LANGCHAIN_API_KEY` · `LANGCHAIN_PROJECT` | (선택) | LangSmith |

---

## 15. 단위·통합 검증 현황 (구현·검증까지만 — 실 운영 적재는 별개)

> 아래는 **fixture·롤백 기준**의 단위/통합 검증이다. "PASS = 구현된 경로가 정상 동작" 의미이며, **실 PR 적재·실연동·LLM 경로는 아직 검증 범위 밖**(§16 참조).

| 검증 스크립트 | 검증 범위 | 결과 (fixture/rollback) |
|------|------|------|
| `main.py` → `validation/eval.py` | 골든 5이슈 정합 (recall 1.0 / false_alarm 0.0) | 🟢 PASS |
| `prepare/sandbox.py` | Docker 컨테이너 pytest 실측 (fixture 20% · 의존성 레포 93.1%) | 🟢 PASS |
| `validation/verify_db.py` | GCP scan_issues/summaries 적재 (트랜잭션+롤백) | 🟢 PASS |
| `validation/verify_e2e.py` | clone-less Docker→탐지→GCP 통합 | 🟢 PASS |
| `validation/verify_trace.py` | agent_traces GCP 로깅(status 매핑·uuid) | 🟢 PASS |

→ **"PASS"의 의미**: 코드 경로가 막힘 없이 도는 것까지만 증명. 실 PR/실 적재/LLM은 M4~M6에서.

---

## 16. 마일스톤 / 로드맵 — "구현 ≠ 완료"

> M1~M3는 **구현·단위 검증까지**만 끝났다(fixture/롤백 기준). 실 적재·실연동은 M4~M6에서 마무리한다. 즉 **현재는 "일단 다 만들어놓고, 운영 환경 붙이며 수정 필요한 단계".**

| 단계 | 목표 | 상태 |
|------|------|------|
| M1 | 골든 탐지기(N+1·복잡도·커버리지·누락함수) + 파이프라인 | 🟢 구현·검증 |
| M2 | Docker 실측 커버리지 + GitHub clone + 의존성 자동설치 | 🟢 구현·검증 |
| M3 | GCP 적재(persist_pg) + agent_traces 로깅 + 메트릭 3종 | 🟢 구현·롤백 검증 (실커밋 X) |
| M4 | `scan_summaries` 팀 영구 생성 → 실커밋 1회 | ⏳ 팀 합의 대기 |
| M5 | LLM 연결(edge_cases·complexity 빅오·memory_leak) + LangSmith harness | ⏳ API 키 필요 |
| M6 | Dev1·Dev4 실연동 E2E (실 PR → 코멘트 등록) | ⏳ 예정 |

---

## 17. 범위 밖 (Out of Scope — MVP)

- F-PERF-04 병목 프로파일링(런타임 측정) — 차기
- 다국어/비-Python 레포 분석 — 차기
- 자체 verdict 판정(=Dev4 영역) · GitHub 코멘트 작성(=Dev4)
- 장기 누적 실수 패턴 테이블(`mistake_patterns`) 소유 — Dev5
- 문서 파이프라인/HITL(=Dev1/KMS 영역)

---

## 18. 확장성 — 미래 가지 (코드 짤 때 막지 않도록)

> PRD MVP는 좁게 지키되, 아래 가지들은 **모듈 시그니처 통일(`detect(repo_path, changed) -> list[Issue]`) + 인프라 분리(샌드박스/LLM/DB 어댑터)** 덕에 향후 쉽게 확장 가능. 새 코드 작성 시 **이 가지들을 막는 결정은 피한다**.

| 가지 | 무엇을 의미하나 | 진입 비용 |
|---|---|---|
| **언어 확장** (JS·TS·Java) | 탐지기 시그니처는 언어 무관. 언어별 AST 어댑터만 추가하면 같은 파이프라인 재사용 | 중 |
| **탐지기 추가** | 6종 외 race condition·dead code·dependency staleness·deprecated API 등 같은 시그니처로 추가 | 낮 |
| **신입별 severity 가중치** | Dev5의 `mistake_patterns`를 읽어 반복 실수에 가중치 → 개인화 피드백 강도 조절 | 낮 |
| **IDE 플러그인** | VS Code/JetBrains에서 PR 올리기 전 로컬 분석 (조기 발견) | 중 |
| **CI/CD 직접 통합** | GitHub Actions 단독 모드 (Dev1 webhook 없이도) | 낮 |
| **시계열 대시보드** | `scan_summaries` 누적 → 팀·개인 커버리지/Major 추이 그래프 | 중 |
| **자기 학습 루프** | LangSmith Eval로 시니어 verdict와 Dev3 출력 비교 → 탐지 임계 자동 조정 | 중·고 |
| **다중 PR 비교** | PR 시리즈 누적 분석 → "이 신입은 N+1 7회→1회로 줄었음" 같은 진보 추적 | 낮 |

### 18.1 가지를 안 막는 4가지 코딩 원칙

1. **탐지기는 `detect(repo_path, changed) -> list[Issue]` 시그니처를 깨지 않는다** — 새 탐지기 추가가 모듈 1개 작성으로 끝나도록.
2. **언어/실행 환경은 어댑터로 격리** — `sandbox.py`가 "파이썬 전용"이 아니라 "샌드박스 어댑터 인터페이스"가 되도록.
3. **개인화 정보(skill_level·previous_pr_issues)는 `Dev3Context`로 받아 전달** — 가중치·강도 조절 훅을 미리 열어둠.
4. **모든 출력은 `scan_id`로 join 가능하게** — 시계열·다중 PR 비교가 SQL 한 줄로 되도록.

---

*Dev3 PRD v1.0 · 근거: `DEV3_TECH_SPEC.md` · 검증된 구현 기준 작성*
