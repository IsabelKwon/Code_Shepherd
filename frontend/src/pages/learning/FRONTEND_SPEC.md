# CodeSheppard — Frontend Specification
# Phase 1: MVP → Phase 2: Multi-Agent
# This file contains every specification needed for the frontend implementation.

---

## Prerequisites — Read Before You Start

> **Working path restriction**
> Create or modify frontend files only inside the path below.
>
> ```
> frontend/src/pages/learning/
> ```
>
> Never modify files outside this path
> (other pages, components, contexts, layouts, etc.).
> If the learning page has to be registered in the existing router or navigation,
> check with the user first.

---

## 0. Check Before Development — How to Connect to the m4 API

### API Base URL
- The m4 service runs on a **separate port (8005)**
- `apiClient` in `frontend/src/lib/api.ts` is only for api-core (port 8000) → **do not use it**
- Use a separate API client or `fetch` directly inside `pages/learning/`

```typescript
// Example of an m4 API client used only inside pages/learning/
// ASSUMPTION: VITE_M4_URL must be added to .env
//   development: VITE_M4_URL=http://localhost:8005
//   inside docker-compose: VITE_M4_URL=http://m4:8005
const M4_BASE = import.meta.env.VITE_M4_URL ?? 'http://localhost:8005';

const m4Api = axios.create({
  baseURL: M4_BASE,
  headers: { 'Content-Type': 'application/json' },
});

// Attach the JWT Bearer token automatically (read from localStorage — same way as api.ts)
m4Api.interceptors.request.use((config) => {
  const token = localStorage.getItem('access_token');
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});
```

### Frontend Routing
- The `/learning` route is **already registered** in `frontend/src/App.tsx:82`
- Just **replace** `frontend/src/pages/learning/Placeholder.tsx` with the real component
- No changes to App.tsx needed

---

## 1. Page Entry Trigger (D10, D20)

When a developer opens the web page, a popup modal is shown immediately.

```
Open the web page
    │
    ▼
Show the popup modal: "Would you like to start learning?"
    ├── click "Yes" → POST /api/learn {}
    └── "No"        → close the popup (nothing else happens)
```

- scan_id is not passed directly — the server extracts user_id from the JWT and finds the latest PR automatically (D19)
- The popup is shown only once per page load
- After clicking "No", show a message that learning is on hold instead of an empty screen (added 2026-06-08, still no API call):
  "You can start learning whenever you feel ready / Refresh the page to see this prompt again at any time"

---

## 2. APIs Called by the Frontend

### POST /api/learn
```
Endpoint: m4 service (M4_BASE/api/learn)
Request:  {}   (no body — the server extracts user_id from the JWT)

Response 202: { "scan_id": "uuid", "plan_ids": ["uuid1", "uuid2", "uuid3"] }
  → scan_id = pull_requests.id (used to build the polling URL)
  → starts generating 3 cards. Returns immediately (async BackgroundTask)

Response 200 (duplicate): { "scan_id": "uuid", "plan_ids": ["uuid1", "uuid2", "uuid3"] }
  → if cards were already generated, returns the existing scan_id + plan_ids
```

### GET /api/pr/{scan_id}
```
Endpoint: m4 service (M4_BASE/api/pr/{scan_id})
Response 200:
{
  "issues": [
    {
      "id": "uuid",
      "keyword": "SQL Injection",
      "severity": "critical",
      "plan": {
        "id": "uuid",
        "status": "pending|running|completed|failed",
        "llm_fallback": false,
        "error_message": null,
        "card_content": { ... },   // present when status=completed
        "ragas_reason": "low_faithfulness|low_relevancy|null",
        "attempt_count": 2
      }
    }
  ]
}
```

### POST /api/complete
```
Endpoint: m4 service (M4_BASE/api/complete)
Request:  { "plan_id": "uuid" }

Response 200: { "id": "uuid", "completed_at": "2026-06-05T..." }
  → duplicate calls allowed (idempotent) — calling again with the same plan_id returns the existing data
```

---

## 3. Status Polling Flow (D2)

POST /api/learn → after receiving 202, start polling with the plan_ids.

```
POST /api/learn → 202 { scan_id, plan_ids }
    │
    └── poll GET /api/pr/{scan_id} every 2 seconds with scan_id
            │
            go through the 3 items of the issues array (each card handled separately):
            ├── issue.plan.status = "pending" | "running"  → show a loading spinner
            ├── issue.plan.status = "completed"            → render that card right away (progressively)
            └── issue.plan.status = "failed"              → show an error message for that card
            
            when to stop polling: when every plan.status in the issues array is
            "completed" or "failed"
            (a mix of completed and failed also stops, as long as all are terminal)
```

---

## 4. Automatic Card Completion (D11)

- No separate "Complete" button
- POST /api/complete is called automatically when the card page loads
- Duplicate calls are not a problem (idempotent)

---

## 5. Card UI Layout

**Normal (before_code present):**
```
┌─────────────────────────────────────────────────────────────────────┐
│ Header                                                              │
│  [{keyword}] — [{name_of_function}]                                 │
│  {programming_language} / {framework} {framework_version}           │
├──────────────────────────────┬──────────────────────────────────────┤
│ Before (problem code)         │ After (fixed code)                  │
│  dark theme, syntax highlight │  dark theme, syntax highlight       │
│  {before_code}                │  fixed code generated by the server │
│  ← input shown as-is          │  (generated by RAG or the LLM)      │
├──────────────────────────────┴──────────────────────────────────────┤
│ Explanation                                                         │
│  Definition + cause (one line, based on the e-commerce context)     │
│  Includes inline code chips (e.g. `Optional`, `null`)               │
│                                                                     │
│  Why it is dangerous (e-commerce context — impact/risk, in detail): │
│    generated by the server for the e-commerce domain                │
│                                                                     │
│ Recommended learning                                                │
│  Study these to understand this issue more deeply:                  │
│  · {title_1} — {description_1}                                      │
│  · {title_2} — {description_2}                                      │
│  (general LLM recommendations if RAG fails / section always shown)  │
│                                                                     │
│ ┌─────────────────────────────────────────────────────────────────┐ │
│ │ Key takeaway (highlighted box)                                  │ │
│ │  {keyword}: one-line summary of the {sub_category} key rule     │ │
│ └─────────────────────────────────────────────────────────────────┘ │
└─────────────────────────────────────────────────────────────────────┘
```

**When before_code = null (no code_snippet):**
```
┌─────────────────────────────────────────────────────────────────────┐
│ Header                                                              │
│  [{keyword}] — [{name_of_function}]                                 │
│  {programming_language} / {framework} {framework_version}           │
├─────────────────────────────────────────────────────────────────────┤
│ After (recommended code example) — full width                       │
│  dark theme, syntax highlighting                                    │
│  code generated by the LLM from internal documents found by RAG     │
├─────────────────────────────────────────────────────────────────────┤
```
- Hide the Before panel (no message, just hide it quietly)
- Render the After code at full width
- Branch: `if (card_content.before_code) { two columns } else { single column }`

---

## 6. QUICK vs DEEP Cards

| Section | QUICK | DEEP |
|------|-------|------|
| Header | keyword + name_of_function | keyword + name_of_function + sub_category |
| Before | code_snippet as-is | code_snippet as-is |
| After | Fixed code (short) | Fixed code (detailed, with comments) |
| Explanation | Definition + cause (one line) + risk in the e-commerce context | Definition + cause (one line) + risk in the e-commerce context (detailed) + (Phase 2) real incident examples |
| Key takeaway box | One-line rule | One-line rule + internal convention stated |
| Recommended learning | Up to 2 recommendations | Up to 3 recommendations |

- The server decides depth and returns it in card_content — the frontend does not calculate it

---

## 6-1. card_content JSON Structure

Full structure stored by the server in `curriculum_plan.card_content`:

```json
{
  "header": {
    "keyword": "SQL Injection",
    "name_of_function": "search_products",
    "sub_category": "input validation",
    "language": "Python",
    "framework": "FastAPI",
    "framework_version": "0.104.0",
    "depth": "deep"
  },
  "before_code": "def search_products(keyword):\n    ...",  // can be null — null without a code_snippet; the frontend renders a single column
  "after_code": "def search_products(keyword):\n    ...",
  "explanation": "definition + cause, based on the e-commerce context",
  "why_dangerous": "SQL injection in product search can expose the whole DB",
  "core_summary": "SQL Injection: handle user input only with parameterized queries",
  "learning_recommendations": [
    {
      "title": "Parameterized Query pattern",
      "description": "How to write safe queries with FastAPI + SQLAlchemy"
    },
    {
      "title": "OWASP Input Validation Guide",
      "description": "Security principles for handling user input"
    }
  ]
}
```

- Show the section even if `learning_recommendations` is an empty array (with the LLM fallback content)
- The frontend null-checks each field before rendering

---

## 7. llm_fallback Label

If `plan.llm_fallback === true`, show a label on the card:
- e.g. "Not based on internal documents (generated by the LLM)"
- Used as a signal of card quality

---

## 8. Handling Error States

| status | Display |
|--------|------|
| `pending` | Loading spinner |
| `running` | Loading spinner |
| `completed` | Render the card |
| `failed` | See "Card Generation Failure Message" below — `plan.error_message` is not shown on the screen |

### Card Generation Failure Message (T6 — Separate User-Friendly Message)

`plan.error_message` is **debugging text** that holds the original `str(exception)` (e.g. `"Gemini API error: 429 rate limit exceeded"`,
`"connection lost"`). It contains technical terms that would confuse regular users,
so the screen only shows a fixed, friendly message in place of the card:

```
┌─────────────────────────────────────────┐
│                                         │
│   Something went wrong while generating │
│   the cards. Please try again shortly   │
│                                         │
└─────────────────────────────────────────┘
```

- Never show `plan.error_message` on the screen — the original exception message exists only for debugging
- If you need to check it during development, only log it, e.g. `console.error("[learn] plan failed:", plan.error_message)`
- Shown independently per card — if only 1 of 3 fails, the other completed cards render normally (same as the "progressive rendering" principle in Section 7)

### No PR Guidance (New)

When the `POST /api/learn` response is **404** (the backend could not find a latest PR):
- Close the popup and show a guidance screen on the whole page
- Give a **friendly guide** instead of an error message

```
┌─────────────────────────────────────────────────────┐
│                                                     │
│  📋  No PRs submitted yet                           │
│                                                     │
│  When you submit a PR, a code review runs           │
│  automatically and creates learning cards for you.  │
│                                                     │
│  [ View PRs on GitHub ]  (external link, optional)  │
│                                                     │
└─────────────────────────────────────────────────────┘
```

- For errors other than 404 (500, network, etc.), show a separate error message
- The guidance screen is rendered in the main content area after the popup closes

---

## 9. Security Notes

- Always escape URLs received from the server, such as `doc_chunk.source_url`, when rendering them (prevents XSS)
- POST /api/learn requests must include a CSRF token (together with the SameSite cookie setting)

---

## 10. Frontend Task (T9)

**T9 (Phase 1, ~20min)** — Build the web page popup modal

**File to work on**: `frontend/src/pages/learning/Placeholder.tsx` → replace with the real component  
(The file can be renamed, e.g. `LearningPage.tsx`, but then the App.tsx import path must change too — App.tsx belongs to another owner, so check with them before editing)

- Popup modal when opening the web page: "Would you like to start learning? Yes/No"
- Click Yes → `m4Api.post('/api/learn', {})` (uses m4Api from Section 0) → receive plan_ids → start polling → render cards
- Click No → close the popup
- When cards finish rendering, automatically `m4Api.post('/api/complete', { plan_id })` × 3

**Check**: click Yes in the popup → 3 cards for the top 3 issues by severity in the latest PR  
**During Phase 1 development**: cards are returned from real data INSERTed directly into the Cloud SQL review_issue table (D34)

**File structure (to create)**:
```
frontend/src/pages/learning/
├── FRONTEND_SPEC.md       ← this file
├── Placeholder.tsx        ← current placeholder (to be replaced)
├── LearningPage.tsx       ← new: popup + polling + card rendering
├── components/
│   ├── LearningModal.tsx  ← "start learning" popup modal
│   ├── LearningCard.tsx   ← card rendering (before/after code + explanation)
│   └── CodeBlock.tsx      ← syntax highlighting (an existing library can be reused)
└── hooks/
    └── useLearningApi.ts  ← m4Api calls + polling logic
```

---

## 11. E2E Test Cases (Phase 2 and Later)

```python
# tests/e2e/test_full_flow.py
test_complete_learning_journey_phase1()
  # click the popup → polling → cards render → automatic completion

test_popup_modal_cancel_does_nothing()
  # click No → no API calls

test_navigate_away_and_return_shows_existing_card()
  # plan already generated → existing cards shown when coming back

test_complete_learning_journey_phase2_multiagent()
  # full Phase 2 flow
```
