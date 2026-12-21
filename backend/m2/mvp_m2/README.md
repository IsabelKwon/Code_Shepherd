# M2 MVP - Static Analysis and Security Scanning

## Included Files

### Backend
- backend/m2/app/main.py — FastAPI endpoints (/analyze/static, /analyze/security)
- backend/m2/app/analyzer.py — runs the Pylint, Radon and Bandit analysis tools
- backend/m2/Dockerfile — container build
- backend/m2/pyproject.toml — dependency definitions

### Frontend
- frontend/src/pages/security/SecurityPage.tsx — static analysis and security scanning page
- frontend/src/components/M2PipelineFlow.tsx — pipeline visualization component
- frontend/src/layouts/AppLayout.tsx — sidebar layout
- frontend/src/App.tsx — registers the /security route

## How to Run
docker compose up -d api-core frontend m2
Open: http://localhost:5173/security

## API
POST http://localhost:8003/analyze/static
POST http://localhost:8003/analyze/security
