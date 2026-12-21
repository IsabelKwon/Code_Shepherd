"""Single place for settings — model names, prompt versions and thresholds all live here only (no hardcoding).

Rules (CLAUDE.md / brief §5.3-6):
- Every LLM call goes through the src/llm.py wrapper and logs the model name + prompt version.
- temperature fixed at 0. No model changes until D3 tuning is done; downgrading ④ judge is never allowed.
"""
from __future__ import annotations

import os

# ── LLM models (per node — sonnet for all nodes; consider Haiku only for ⑤ in D4: brief §9.5) ──
TEMPERATURE: float = 0.0
MODELS: dict[str, str] = {
    "extract_concepts": "claude-sonnet-4-6",
    "check_sufficiency": "claude-sonnet-4-6",
    "judge": "claude-sonnet-4-6",          # Permanently fixed — no downgrade
    "compose_comment": "claude-sonnet-4-6",
}

# ── prompt versions (always bump the version when editing a prompt file/string) ──
PROMPT_VERSIONS: dict[str, str] = {
    "extract_concepts": "v1",
    "check_sufficiency": "v1",
    "judge": "v1",
    "compose_comment": "v1",
}

# ── token limits (brief §9.4 input diet) ──
MAX_TOKENS: dict[str, int] = {
    "extract_concepts": 800,
    "check_sufficiency": 800,
    "judge": 4096,  # Was 2000 → prevents the JSON response from being cut off when reviewing large PR diffs
    "compose_comment": 800,
}

# ── embeddings / vector store (integration invariant: bge-m3 (ollama, 1024d) by default, openai fallback) ──
# Switch with .env only: EMBEDDING_PROVIDER / OLLAMA_BASE_URL (Docker=host.docker.internal)
EMBEDDING_PROVIDER: str = os.getenv("EMBEDDING_PROVIDER", "ollama")
OLLAMA_BASE_URL: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_EMBED_MODEL: str = os.getenv("OLLAMA_EMBED_MODEL", "bge-m3")
EMBEDDING_MODEL: str = "text-embedding-3-small"   # openai fallback model
EMBEDDING_DIMS: dict[str, int] = {"ollama": 1024, "openai": 1536}
CHROMA_DIR: str = os.getenv("CHROMA_DIR", ".chroma")
CHROMA_COLLECTION: str = "kms_rules"
CORPUS_DIR: str = "corpus"

# ── search and sufficiency check (brief §2.5 defaults — tuned in D3) ──
SYNONYMS_PER_CONCEPT: int = 3
TOP_K: int = 5                  # top-k per query
MAX_REQUERY: int = 1            # Total limit across the pipeline (contracts: requery_count)
MAX_JUDGE_CHUNKS: int = 6       # Cap after deduplicating the judge input chunks (6–8)

# ── cache (brief §9.1 — required from D2) ──
LLM_CACHE_DIR: str = os.getenv("LLM_CACHE_DIR", ".cache/llm")
EMBED_CACHE_DIR: str = os.getenv("EMBED_CACHE_DIR", ".cache/embed")
