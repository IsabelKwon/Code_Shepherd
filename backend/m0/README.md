# m0 — KMS Ingestion Stub

**Scope**: internal documents (PDF/DOCX/PPTX/TXT) → Markdown conversion → chunking → pgVector storage.

Currently a **stub** — only the `/health` and `/ingest` contract endpoints are implemented.

## Extension Points

Replace the `ingest()` function in `app/main.py` with the real pipeline:
1. Parse documents with UnStructured.io → convert to Markdown
2. Validate the Markdown (quality score ≥ 0.8)
3. Parent/Child chunking
4. Store in pgVector

## Alembic

Empty skeleton — the m0 owner adds the table schemas they need.
Shared tables such as `users` and `teams` are owned by the `api-core` Alembic setup (reference them by FK only).

## Running

```bash
docker compose up m0
```

## Tests

```bash
uv run pytest tests/
```
