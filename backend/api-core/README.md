# api-core

**Scope**: GitHub OAuth login, user/team management, JWT authentication/sessions, health checks.

## Running

```bash
# Docker Compose (recommended)
docker compose up api-core

# Run directly (development)
cd backend/api-core
uv sync
uv run uvicorn app.main:app --reload --port 8000
```

## Tests

```bash
uv run pytest tests/ --cov=app --cov-report=term-missing
```

Coverage gate: **≥ 80%**

## Database Migrations

```bash
uv run alembic upgrade head      # Apply the latest schema
uv run alembic downgrade base    # Roll back
uv run alembic revision --autogenerate -m "desc"  # Create a new migration
```

## Endpoint Summary

| Method | Path | Description |
|--------|------|------|
| GET | /health | Health check (verifies the DB connection) |
| GET | /auth/authorize | Start GitHub OAuth |
| GET | /auth/callback | OAuth callback → issue JWT |
| GET | /auth/me | Current user |
| POST | /auth/logout | Invalidate the session |
| POST | /auth/refresh | Refresh the access token |
| GET | /users?search= | Search users |
| GET | /teams | List my teams |
| POST | /teams | Create a team |
| PATCH | /teams/{id} | Update a team (lead only) |
| DELETE | /teams/{id} | Delete a team (lead only) |
| GET | /teams/{id}/members | List members |
| POST | /teams/{id}/members | Add a member (lead only) |
| DELETE | /teams/{id}/members/{uid} | Remove a member (lead only) |
| PATCH | /teams/{id}/members/{uid} | Change a member's role (lead only) |
| GET | /teams/{id}/prs | PR status (stub) |
| POST | /prs/{id}/approve | Approve a PR (stub) |

## Authorization Policy

- Unauthenticated → 401
- Accessing a team's resources without being a member → 403
- A regular member managing the team (update/delete/member changes) → 403
- Removing or demoting the last lead → 409

## Extension Points

- `app/services/auth_service.py`: add OAuth scopes, extend social login
- `app/models/`: extend the domain models (PR, Review, etc.)
- `app/routers/`: add new domain routers
- `alembic/versions/`: add schema migrations (owned by api-core)
