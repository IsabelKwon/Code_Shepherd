"""Dev3 configuration constants — all thresholds, timeouts and model names are managed here (no hardcoding)."""
import os

# --- Test coverage ---
COVERAGE_THRESHOLD: float = float(os.getenv("COVERAGE_THRESHOLD", "0.80"))

# --- N+1 detection: DB call method names (start with a narrow set — PRD §5.4, §18)
# .get/.all/.first/.count are excluded because they clash with common method names
DB_CALL_NAMES: frozenset[str] = frozenset(
    os.getenv("DB_CALL_NAMES", "query,execute,filter,fetchone,fetchall,scalar").split(",")
)

# --- Complexity detection: nested loop depth ---
COMPLEXITY_MINOR_DEPTH: int = int(os.getenv("COMPLEXITY_MINOR_DEPTH", "2"))
COMPLEXITY_MAJOR_DEPTH: int = int(os.getenv("COMPLEXITY_MAJOR_DEPTH", "3"))

# --- Timeouts (seconds) ---
AGENT_TIMEOUT_S: int = int(os.getenv("AGENT_TIMEOUT_S", "30"))
DOCKER_TIMEOUT_S: int = int(os.getenv("DOCKER_TIMEOUT_S", "120"))
COV_TIMEOUT_S: int = int(os.getenv("COV_TIMEOUT_S", "15"))
LLM_TIMEOUT_S: int = int(os.getenv("LLM_TIMEOUT_S", "8"))

# --- LLM (standardized on Gemini 2.5 Flash) ---
LLM_MODEL: str = os.getenv("LLM_MODEL", "gemini-2.5-flash")
GOOGLE_API_KEY: str = os.getenv("GOOGLE_API_KEY", "")
LLM_MAX_RETRY: int = int(os.getenv("LLM_MAX_RETRY", "2"))
LLM_CONFIDENCE_MIN: float = float(os.getenv("LLM_CONFIDENCE_MIN", "0.7"))

# --- Observability (LangSmith) ---
LANGCHAIN_API_KEY: str = os.getenv("LANGCHAIN_API_KEY", "")
LANGCHAIN_PROJECT: str = os.getenv("LANGCHAIN_PROJECT", "dev3-test-performance")

# --- Validation ---
FALSE_ALARM_THRESHOLD: float = float(os.getenv("FALSE_ALARM_THRESHOLD", "0.10"))
SANDBOX_IMAGE: str = os.getenv("SANDBOX_IMAGE", "dev3-sandbox")

# --- RAG (in-house convention search — plan B: Dev3 does its own embedding and pgvector search) ---
# Absolute rule (risk 1): the same embedding model for storing and searching → used only in rag/embedder.py.
EMBED_MODEL: str = os.getenv("EMBED_MODEL", "BAAI/bge-m3")  # Model shared by storing and searching
EMBED_DIM: int = int(os.getenv("EMBED_DIM", "1024"))        # BGE-M3 vector dimension
RAG_SCORE_MIN: float = float(os.getenv("RAG_SCORE_MIN", "0.5"))  # Hallucination prevention threshold (risk, honesty)
KMS_SEARCH_URL: str = os.getenv("KMS_SEARCH_URL", "")  # (Leftover from plan A, unused, kept for backward compatibility)
