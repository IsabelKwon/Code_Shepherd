# m1 — Orchestrator

**Scope**: receive GitHub PR webhooks → verify HMAC → deterministic routing → call modules → trace logging.

## Running

```bash
docker compose up m1
```

## Tests

```bash
uv run pytest tests/ --cov=app --cov-report=term-missing
```

Coverage gate: **≥ 80%**

## Routing Rules (Deterministic)

| Trigger | Modules called |
|--------|-----------|
| `POST /triggers/pr` | m2(static) → m2(security) → m3(tests) → m3(perf) → m4(evaluate) |
| `POST /triggers/document` | m0(ingest) |

## Trace Logging

Every module call is logged as structlog JSON:
```json
{
  "event": "module_call",
  "module": "m2",
  "endpoint": "/analyze/static",
  "status": 200,
  "elapsed_ms": 120,
  "trace_id": "uuid",
  "task_id": "uuid"
}
```

## Extension Points

- `app/routers/triggers.py`: add new trigger types
- `app/clients/module_clients.py`: add new module clients
- `shared/contracts.py`: add new DTOs (contract changes require agreement from the whole team)
