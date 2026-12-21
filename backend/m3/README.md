# Dev3 Code Review Agent (5-Day MVP)

An agent that takes a PR diff and leaves review comments **grounded only in the company's internal KMS conventions**.
A general code review AI judges by the world's standards; this agent judges by **our company's standards**. And when it doesn't know, it says so.

- Master brief: [DEV3_MVP_KICKOFF.md](DEV3_MVP_KICKOFF.md) · PRD/architecture: [docs/PRD.md](docs/PRD.md) · Contracts: [contracts/](contracts/README.md)

## Three Differentiators (Proven in the Demo)

1. **Cited evidence** — every finding carries a rule_id, § and source. Quotes are automatically checked against the original corpus text (hallucination check).
2. **Honest reporting of guideline gaps** — when no guideline exists, it makes nothing up; it files a gap report and proposes a new guideline.
3. **Hot swap** — editing a guideline document and running `make reindex` changes the verdict with no code changes.

## Quick Start

```bash
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
# Put your keys in .env at the repo root (see .env_example — never commit the values):
#   ANTHROPIC_API_KEY / OPENAI_API_KEY / GITHUB_TOKEN / GITHUB_WEBHOOK_SECRET
# The default embedding is bge-m3 — requires ollama running + `ollama pull bge-m3` (fallback: EMBEDDING_PROVIDER=openai)

make reindex     # corpus → Chroma indexing (also used for the hot swap)
make eval        # Evaluate the 12-PR golden set → detection/false positive/hallucination/guideline gap report
make demo        # Streamlit demo (walkthrough: docs/DEMO_SCRIPT.md)
make webhook     # Flask webhook server — expose it with ngrok http 5000

# Drop-in m3 for the team stack (port 8004, M3ReviewRequest/Response contract):
.venv\Scripts\uvicorn src.adapters.http_adapter:app --port 8004
docker build -t dev3-m3:latest .   # Docker steps: docs/INTEGRATION_GUIDE.md
```

If make is not available on Windows, run the same targets as `.\make.bat eval`.

## Team Integration (D5)

- Integration readiness: [docs/INTEGRATION_READINESS.md](docs/INTEGRATION_READINESS.md) — summary of gates G1~G4
- Compose replacement steps (no changes to team files): [docs/INTEGRATION_GUIDE.md](docs/INTEGRATION_GUIDE.md)
- Analysis of the authoritative m1→m3 contract: [docs/FRONTEND_INTEGRATION.md](docs/FRONTEND_INTEGRATION.md)
- Final numbers: **golden set 12/12 PASS** (detection 6/6 · 0 false positives · 0% hallucination · guideline gaps 2/2, bge-m3 1024d)

## Structure

```
contracts/   Contract schemas (do not edit · gate 2)     src/nodes/   6 nodes (⓪~⑤)
corpus/      5~8 internal convention Markdown files      src/graph.py LangGraph assembly
golden/      12-PR golden set (do not edit · gate 1)     src/adapters webhook / streamlit
eval/        Evaluation harness (make eval)              src/ingestion.py  corpus→Chroma
app/         Streamlit UI                                examples/    Reference example for the LangGraph version
```

Models: `claude-sonnet-4-6` for all nodes · temperature 0 · default embedding `bge-m3` (ollama, 1024d) · fallback `text-embedding-3-small` · all configured in one place, [src/config.py](src/config.py).
