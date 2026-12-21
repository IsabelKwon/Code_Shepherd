# GitHub PR Webhook Setup

The webhook must be connected to **the same repository** as the `owner/repo` registered when the team was created. Otherwise PRs are not stored in the `pull_requests` table.

## Endpoint

- **URL**: `http(s)://<m1-host>:8001/triggers/pr`
- **Content type**: `application/json`
- **Secret**: `GITHUB_WEBHOOK_SECRET` in `.env` (HMAC SHA-256)
- **Events**: Pull requests

## Flow

1. GitHub → m1 `POST /triggers/pr` (signature verification)
2. m1 → api-core `POST /internal/pr-ingest` (`X-Internal-Token: INTERNAL_SERVICE_TOKEN`)
3. api-core: match `teams.github_repo_full_name` → author `users.github_id` → `pull_requests` upsert
4. m1: m2/m3/m4 stub pipeline (same as before)
5. UI: `GET /teams/{team_id}/prs` — team leads see the whole team, members see only their own PRs

## When Ingest Is Skipped (HTTP 200, `status: "skipped"`)

- The repository is not registered
- The GitHub login does not exist on the platform
- The PR author is not a member of the team

## Local Compose

m1 and api-core in `docker-compose.yml` use the same `.env`. Minimum values:

```env
GITHUB_WEBHOOK_SECRET=<github-webhook-secret>
INTERNAL_SERVICE_TOKEN=dev-internal-token
API_CORE_URL=http://api-core:8000
```
