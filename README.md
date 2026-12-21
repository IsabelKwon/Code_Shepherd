# Code Shepherd

A multi-agent platform that reviews pull requests, manages a team's internal knowledge, and turns each developer's review issues into personalized learning cards.

This was a six-person team project. **My part was Module 4: the personalized learning recommendation pipeline and its frontend page.** See [My Contribution](#my-contribution).

## How It Works

1. A GitHub pull request webhook reaches the orchestrator (`m1`).
2. The orchestrator calls the analysis modules: static analysis and security (`m2`), then tests and performance (`m3`).
3. Module 4 takes a developer's review issues and generates learning cards grounded in the team's own documents. The review modules share issues with it through the `review_issue` table. With Docker, `m3` saves its findings there; `m2` does so only when `M2_PERSIST_ENABLED=true` is set.
4. Internal documents enter the knowledge base through `m0`, which parses, validates, chunks and embeds them for search.

The team demonstrated this flow end to end, from submitting a pull request to viewing the learning cards.

## My Contribution

I designed and built Module 4 end to end:

- **Backend** ([`backend/m4`](backend/m4)): the multi-agent card pipeline, the learning API, and the database tables and migrations
- **Frontend** ([`frontend/src/pages/learning`](frontend/src/pages/learning)): the learning page, with expandable cards, live status updates, and empty and error states
- **Tests and specification:** the module's test suite and its [design document](backend/m4/BACKEND_SPEC.md)

When a developer clicks "learn", the service selects 3 issues from their latest reviewed pull request, newest first with severity as the tiebreaker, and generates one card for each. A card explains the problem, shows corrected code, and recommends what to study next.

```
Review issue + developer history
        │
        ▼
Curator agent ──► decides depth, focus, analogy and search queries
        │
        ▼
RAG search (pgvector) ──► concept, convention and learning documents
        │
        ▼
Builder agent ──► writes the card as JSON
        │
        ▼
Validator (RAGAS) ──► faithfulness and answer relevancy, both ≥ 0.7
        │
        ├─ pass ──► save the card
        └─ fail ──► the Curator revises its plan and searches again (up to 3 attempts)
```

Design decisions worth a look:

- **Personalization:** recurring mistakes and weak areas from past reviews shape each card. High-severity or repeated issues get a deeper explanation.
- **Issue-aware retrieval:** when the Curator finds an issue unrelated to security or performance, the search moves to a category that fits instead of returning generic guidelines.
- **Targeted retries:** a faithfulness failure narrows the search, while a relevancy failure changes how the topic is explained.
- **Failure handling:** model calls have timeouts, so a stalled call ends as a recorded failure instead of leaving a card stuck in "running". If validation fails three times, the card is generated without retrieved documents and flagged as a fallback.
- **Concurrency:** the API responds immediately and generates the three cards in parallel in the background, so one failed card does not affect the others. Duplicate requests for the same issue do not create duplicate cards.
- **Observability:** LangSmith traces group every step of a card under one trace ID. Through the team's shared agent harness, each run's latency, status and errors are also saved to PostgreSQL.
- **Debugging with real data:** some cards came back with nearly identical recommendations. I investigated the stored records and the retrieval logic, then changed the search and the prompt so that recommendations relate to the specific code under review.
- **Tests:** 96 passing tests with mocked model calls, covering the pipeline, agents, API routes and search adapter.

Details are in the [Module 4 README](backend/m4/README.md).

## Modules

| Path | Port | Responsibility |
|------|------|------|
| `backend/api-core` | 8000 | GitHub OAuth login, users, teams, JWT authentication |
| `backend/m1` | 8001 | Orchestrator: receives PR webhooks and calls the other modules |
| `backend/m0` | 8002 | Knowledge base: document pipeline, human review queue, search and RAG chat |
| `backend/m2` | 8003 | Static analysis and security scanning |
| `backend/m3` | 8004 | Test and performance analysis, plus a review agent that cites internal conventions |
| **`backend/m4`** | 8005 | **Personalized learning cards (my module)** |
| `backend/m5` | 8006 | Knowledge graph queries and YouTube learning recommendations |
| `backend/m6` | 8007 | Concept extraction into Neo4j, with review before changes are committed |
| `backend/_shared` | – | Shared configuration, database, authentication, logging and contracts |
| `frontend` | 5173 | React web app |

## Tech Stack

- **Backend:** Python, FastAPI, SQLAlchemy, Alembic, Celery, Redis
- **AI:** Gemini, LangGraph, LangSmith, RAGAS, Ollama (bge-m3 embeddings)
- **Data:** PostgreSQL with pgvector, Neo4j
- **Frontend:** React, TypeScript, Vite, Tailwind CSS, TanStack Query
- **Infrastructure:** Docker Compose, Google Cloud SQL

## Getting Started

You need Docker with Docker Compose, and a Google Cloud service account key for the Cloud SQL Auth Proxy.

```bash
cp .env.example .env
# Fill in the values in .env
mkdir -p secrets
# Place your key at secrets/sa-key.json

docker compose run --rm api-core uv run alembic upgrade head
docker compose up --build
```

Open the app at http://localhost:5173. Each backend service has a health check, for example:

```bash
curl http://localhost:8005/health
```

## Tests

```bash
docker compose run --rm m4 uv run pytest        # Replace m4 with any backend service
docker compose run --rm frontend npm run test
```

## A Note on Language

The knowledge base was built for Korean documents. Category names, LLM prompts, parsing rules and some test data are in Korean because the application depends on them.
