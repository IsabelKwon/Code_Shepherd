# m3 — Test Verification and Performance Analysis Stub

**Scope**: test coverage measurement, edge case detection, N+1 query detection, performance analysis.

Currently a **stub** — only the contract endpoints are implemented.

## Extension Points

- `POST /verify/tests`: measure pytest coverage, raise a Major issue below 80%
- `POST /analyze/performance`: detect N+1 queries, warn on O(n²), detect memory leak patterns
