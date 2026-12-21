# m5 — GraphDB + YouTube (Independent Module)

**Scope**: separate document upload → entity/relation extraction (`doc_id` required) → Neo4j storage, and keyword-based YouTube learning resource recommendations.

**Decoupled** from the Module 1 orchestrator — called directly by the frontend or the upload API.

Currently a **stub** — only the contract endpoints are implemented.

## Endpoints

| Method | Path | Description |
|--------|------|------|
| `GET` | `/health` | Health check |
| `POST` | `/extract` | LLM entity/relation extraction → Neo4j |
| `POST` | `/youtube/recommend` | Keyword-based YouTube recommendations (MVP) |

## Extension Points

- `POST /extract`: extract entities and relations from document body/metadata, then upsert into Neo4j Aura (or the compose `neo4j` service)
- `POST /youtube/recommend`: search learning videos by extracted keywords or tags related to the `doc_id`
- LangSmith trace: tracked per `task_id` / `doc_id`

## Running Locally

```bash
# Via compose (including neo4j + m5)
docker compose up m5 neo4j

curl http://localhost:8006/health
```
