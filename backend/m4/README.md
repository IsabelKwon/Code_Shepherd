# Module 4: Personalized Learning Cards

Turns a developer's code review issues into short learning cards, grounded in the team's internal documents.

## Flow

1. `POST /api/learn` finds the user's latest reviewed pull request and selects 3 issues, newest first with severity as the tiebreaker. It responds with `202` and generates the cards in the background.
2. The frontend polls `GET /api/pr/{scan_id}` until each card is `completed` or `failed`.
3. `POST /api/complete` records when the developer studied a card.

## Pipeline

| Step | Model | What it does |
|------|------|------|
| Curator | `gemini-2.5-flash` | Uses the issue and the developer's past mistakes to choose depth, focus, analogy, key points and search queries |
| Search | `bge-m3` (Ollama, 1024 dimensions) | Runs three pgvector searches: concepts, coding conventions and learning material |
| Builder | `gemini-2.5-flash` | Writes the card as JSON, including the corrected code |
| Validator | `gemini-2.5-pro` with RAGAS | Scores faithfulness and answer relevancy. Both must be at least 0.7 |

If validation fails, the Curator receives the reason and the search runs again, up to 3 attempts in total. After that, the card is generated without retrieved documents and stored with `llm_fallback = true`.

## Code Map

| File | Contents |
|------|------|
| `app/api/routes.py` | Learning endpoints and background card generation |
| `app/pipeline/curator_agent.py` | Curator agent |
| `app/pipeline/learn_pipeline.py` | Builder, validator, retry loop and fallback |
| `app/kms/search_adapter.py` | Embeddings and vector search behind a replaceable interface |
| `app/models/` | `review_issue` and `curriculum_plan` tables |
| `BACKEND_SPEC.md` | Full specification and design decisions |

## Running

Requires `GEMINI_API_KEY`, database settings in the root `.env`, and Ollama with the `bge-m3` model.

```bash
docker compose up m4
```

## Tests

Model and embedding calls are mocked, so no API key is needed.

```bash
uv run pytest
```

## Current Limits

- `POST /evaluate` and `POST /curriculum` in `app/main.py` are still contract stubs.
- The pipeline reads issues from the `review_issue` table. `m3` writes to it when `ENABLE_DB_WRITE=true` (set in its Dockerfile), and `m2` when `M2_PERSIST_ENABLED=true` (off by default). During development of this module, test issues were inserted directly.
