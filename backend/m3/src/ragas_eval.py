"""RAGAS quality evaluation — context_precision + faithfulness.

Skipped automatically with USE_MOCK_LLM=true.
LLM: claude-haiku-4-5-20251001 (langchain-anthropic) first, OpenAI gpt-4o-mini as the fallback.
"""
from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

_RAGAS_LLM_MODEL = "claude-haiku-4-5-20251001"
_OPENAI_FALLBACK = "gpt-4o-mini"


def _patch_langchain_compat() -> None:
    """Compatibility shim between ragas 0.4.x and the latest langchain stack (core 1.x, community 0.4.x).

    ragas 0.4.3 imports two private/legacy APIs:
    1. langchain_community.chat_models.vertexai.ChatVertexAI (removed in community 0.4.x)
    2. langchain_core.runnables.base._get_schema_field_definition (removed in core 1.x)

    Patches each of them so that importing ragas succeeds.
    """
    import sys
    import types

    # ① vertexai path
    if "langchain_community.chat_models.vertexai" not in sys.modules:
        stub = types.ModuleType("langchain_community.chat_models.vertexai")
        try:
            from langchain_google_vertexai import ChatVertexAI
            stub.ChatVertexAI = ChatVertexAI
        except ImportError:
            stub.ChatVertexAI = type("ChatVertexAI", (), {})
        sys.modules["langchain_community.chat_models.vertexai"] = stub
        parent = sys.modules.get("langchain_community.chat_models")
        if parent is not None:
            parent.vertexai = stub

    # ② _get_schema_field_definition (removed in langchain_core >= 1.x)
    try:
        import langchain_core.runnables.base as _lc_rb
        if not hasattr(_lc_rb, "_get_schema_field_definition"):
            def _get_schema_field_definition(field):  # noqa: ANN001, ANN202
                """Compatibility stub for ragas 0.4.x."""
                return {}
            _lc_rb._get_schema_field_definition = _get_schema_field_definition
    except Exception:
        pass


def evaluate_ragas(question: str, answer: str, contexts: list[str]) -> dict[str, float]:
    """RAGAS context_precision + faithfulness evaluation. Returns an empty dict on error / in mock mode."""
    if os.getenv("USE_MOCK_LLM", "false").lower() == "true":
        return {}
    if not question or not answer or not contexts:
        return {}
    try:
        _patch_langchain_compat()
        from ragas import evaluate
        from ragas.dataset_schema import EvaluationDataset, SingleTurnSample
        from ragas.llms import LangchainLLMWrapper
        from ragas.metrics import Faithfulness, LLMContextPrecisionWithoutReference

        # Anthropic Haiku first, OpenAI fallback
        try:
            from langchain_anthropic import ChatAnthropic
            llm = LangchainLLMWrapper(ChatAnthropic(model=_RAGAS_LLM_MODEL, temperature=0))
        except ImportError:
            from langchain_openai import ChatOpenAI
            llm = LangchainLLMWrapper(ChatOpenAI(model=_OPENAI_FALLBACK, temperature=0))

        metrics = [
            LLMContextPrecisionWithoutReference(llm=llm),
            Faithfulness(llm=llm),
        ]

        sample = SingleTurnSample(
            user_input=question,
            response=answer,
            retrieved_contexts=contexts,
        )
        dataset = EvaluationDataset(samples=[sample])
        result = evaluate(dataset, metrics=metrics)

        scores: dict[str, float] = {}
        raw: dict = result.scores[0] if result.scores else {}
        for key, val in raw.items():
            k = str(key).lower()
            if "precision" in k:
                scores["context_precision"] = float(val)
            elif "faithfulness" in k:
                scores["faithfulness"] = float(val)
        return scores
    except Exception as exc:
        log.warning("ragas eval skipped: %s", exc)
        return {}
