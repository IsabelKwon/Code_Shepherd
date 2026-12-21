"""pr-comment-agent configuration constants and environment variables."""
import os

# ── verdict thresholds ──
CRITICAL_ESCALATE_THRESHOLD: int = 1
MAJOR_REWORK_THRESHOLD: int = 3

# ── developer skill levels ──
SKILL_LEVELS: frozenset[str] = frozenset({"junior", "mid", "senior"})

# ── LLM (standardized on Gemini 2.5 Flash) ──
LLM_MODEL: str = os.getenv("LLM_MODEL", "gemini-2.5-flash")
GOOGLE_API_KEY: str = os.getenv("GOOGLE_API_KEY", "")

# ── external services ──
GITHUB_TOKEN: str = os.getenv("GITHUB_TOKEN", "")
GITHUB_REPO: str = os.getenv("GITHUB_REPO", "")  # "owner/repo"

# ── observability (LangSmith) ──
LANGCHAIN_API_KEY: str = os.getenv("LANGCHAIN_API_KEY", "")
LANGCHAIN_PROJECT: str = os.getenv("LANGCHAIN_PROJECT", "dev3-pr-comment")
