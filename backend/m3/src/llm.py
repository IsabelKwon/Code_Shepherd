"""LLM call wrapper — every Anthropic call goes through this module only.

Responsibilities (brief §5.3-6, §9):
1. Use only MODELS/PROMPT_VERSIONS/MAX_TOKENS from src/config.py (no hardcoding)
2. Log every call: node, model, prompt_version, cache_hit, latency_ms
3. Disk cache: sha256(model name+system+user) → .cache/llm/ (temperature 0 → lossless)
4. Anthropic prompt caching: cache_control on the system message (fixed prefix)
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import anthropic
from dotenv import load_dotenv

from src.config import LLM_CACHE_DIR, MAX_TOKENS, MODELS, PROMPT_VERSIONS, TEMPERATURE

load_dotenv()

_client: anthropic.Anthropic | None = None


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


def call_llm(node: str, system_prefix: str, user_suffix: str) -> str:
    """Calls one node. Returns: the model's text response (no API call on a disk cache hit)."""
    model = MODELS[node]
    prompt_version = PROMPT_VERSIONS[node]
    max_tokens = MAX_TOKENS[node]

    cache_key = hashlib.sha256(
        f"{model}\n{system_prefix}\n{user_suffix}".encode("utf-8")
    ).hexdigest()
    cache_dir = Path(LLM_CACHE_DIR)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file = cache_dir / f"{cache_key}.txt"

    if cache_file.exists():
        print(
            f"[llm] node={node} model={model} prompt={prompt_version} "
            f"cache_hit=True",
            flush=True,
        )
        return cache_file.read_text(encoding="utf-8")

    t0 = time.time()
    resp = _get_client().messages.create(
        model=model,
        max_tokens=max_tokens,
        temperature=TEMPERATURE,
        system=[
            {
                "type": "text",
                "text": system_prefix,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=[{"role": "user", "content": user_suffix}],
    )
    latency_ms = int((time.time() - t0) * 1000)

    result = resp.content[0].text
    cache_file.write_text(result, encoding="utf-8")

    print(
        f"[llm] node={node} model={model} prompt={prompt_version} "
        f"cache_hit=False latency_ms={latency_ms}",
        flush=True,
    )
    return result
