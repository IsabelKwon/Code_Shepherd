"""
Gemini LLM singletons + tenacity retry wrapper.

Provides two LLM paths depending on the pipeline stage.

Fast path  (stage1·stage2·stage5b): thinking_budget=0, temperature=1
  - Google API constraint: temperature must be 1 when thinking_budget=0
  - Tasks with clear criteria, such as conversion and validation → prioritize latency

Quality path (stage5 metadata extraction): thinking enabled, temperature=0.5
  - Tasks needing ambiguous judgment, such as category classification → prioritize accuracy
  - Called once per document, so +3~5 seconds of extra latency is acceptable

- Keeps one instance of each per process (singletons)
- call_gemini_with_retry(): fast path, up to 2 retries
- call_gemini_quality(): quality path, up to 2 retries
"""

from __future__ import annotations

import logging
import os
from typing import Any

from tenacity import retry, stop_after_attempt, wait_exponential

logger = logging.getLogger(__name__)

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
GEMINI_API_KEY = os.getenv("GOOGLE_API_KEY", "")
GEMINI_THINKING_BUDGET = int(os.getenv("GEMINI_THINKING_BUDGET", "1024"))

try:
    from langchain_google_genai import ChatGoogleGenerativeAI
except ImportError:
    ChatGoogleGenerativeAI = None  # type: ignore[assignment,misc]

_gemini_llm = None
_gemini_llm_quality = None


def _get_gemini_llm() -> Any:
    """
    Fast path singleton: thinking disabled, latency first.

    With thinking_budget=0, the Google API forces temperature=1.
    Used by Stage1 (conversion), Stage2 (validation) and Stage5b (metadata validation).
    """
    global _gemini_llm
    if _gemini_llm is None:
        init_kwargs: dict = {
            "model": GEMINI_MODEL,
            "google_api_key": GEMINI_API_KEY,
            "temperature": 1,  # Value forced by the API when thinking_budget=0
        }
        if "2.5" in GEMINI_MODEL:
            init_kwargs["thinking_budget"] = 0
        _gemini_llm = ChatGoogleGenerativeAI(**init_kwargs)
    return _gemini_llm


def _get_gemini_llm_quality() -> Any:
    """
    Quality path singleton: thinking enabled, accuracy first.

    With thinking enabled, temperature can be set freely.
    Used for Stage5 metadata extraction, which needs ambiguous judgment such as category classification.
    """
    global _gemini_llm_quality
    if _gemini_llm_quality is None:
        init_kwargs: dict = {
            "model": GEMINI_MODEL,
            "google_api_key": GEMINI_API_KEY,
            "temperature": 0.1,
        }
        if "2.5" in GEMINI_MODEL:
            init_kwargs["thinking_budget"] = GEMINI_THINKING_BUDGET
        _gemini_llm_quality = ChatGoogleGenerativeAI(**init_kwargs)
    return _gemini_llm_quality


def parse_gemini_json(raw: str) -> dict:
    """Parse a JSON object from a Gemini response.

    Gemini sometimes wraps its output in a ```json ... ``` code block.
    This function strips that wrapper and parses only the raw JSON.

    Raises:
        json.JSONDecodeError: when JSON parsing fails
    """
    import json

    raw = raw.strip()
    if raw.startswith("```"):
        parts = raw.split("```")
        inner = parts[1] if len(parts) > 1 else ""
        if inner.startswith("json"):
            inner = inner[4:]
        raw = inner.strip()
    return json.loads(raw)


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    reraise=True,
)
async def call_gemini_with_retry(messages: list) -> Any:
    """
    Fast path: thinking disabled, up to 2 retries.
    Used by Stage1, Stage2 and Stage5b.
    """
    llm = _get_gemini_llm()
    return await llm.ainvoke(messages)


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=10),
    reraise=True,
)
async def call_gemini_quality(messages: list) -> Any:
    """
    Quality path: thinking enabled, up to 2 retries.
    Used for Stage5 metadata extraction (category classification accuracy first).
    """
    llm = _get_gemini_llm_quality()
    return await llm.ainvoke(messages)
