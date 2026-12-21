# m2 — Static Analysis and Security Scanning Stub

**Scope**: ESLint/Pylint static analysis, OWASP security scanning.

Currently a **stub** — only the contract endpoints are implemented.

## Extension Points

- `POST /analyze/static`: run ESLint/Pylint, measure cyclomatic complexity, detect code smells
- `POST /analyze/security`: SQL Injection, XSS/CSRF, CVE scanning, OWASP Top 10
- Output must follow the `M2AnalyzeResponse` contract in `shared/contracts.py`
