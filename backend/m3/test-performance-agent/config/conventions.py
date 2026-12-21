"""In-house coding conventions — quantitative criteria (structured data, not RAG).

⚠️ Risk 3 (RAG design doc §5ⓐ): parsing quantitative rules such as coverage % from natural-language documents
could break the PR pass/fail decision (a disaster). So the quantitative criteria are managed not with RAG
but in the structured dicts here. If the team changes a criterion, only this file needs editing.

(Qualitative guides/explanations are quoted in comments through RAG — see augment.py. Separate roles.)
"""
from __future__ import annotations

# In-house line coverage criteria per module — **hardcoded fallback** (used only when the DB cannot be read).
# The source of truth is normally GCP convention_policies('coverage'), read by policy_store.
# 'default' is the default value for everything else.
COVERAGE_RULES: dict[str, float] = {
    "default": 0.80,
    "payment": 0.90,   # Payment module — stricter
    "auth": 0.90,      # Auth module — stricter
    "legacy": 0.70,    # Legacy — relaxed
}


def coverage_rules() -> dict[str, float]:
    """Coverage criteria dict. DB (convention_policies) first, hardcoded fallback otherwise.

    Risk 3: policy_store reads the numbers exactly from jsonb (not an LLM). If the DB params have no
    'default', the data is considered broken and the fallback is used (safe).
    """
    from config import policy_store  # Lazy import (safe module load order)

    params = policy_store.get_params("coverage")
    if isinstance(params, dict) and "default" in params:
        return params
    return COVERAGE_RULES


def threshold_for(file_path: str) -> float:
    """Returns the in-house coverage criterion based on the module in the file path.

    If the path contains a module keyword (payment/auth/legacy etc.), that criterion is used,
    otherwise default. Criteria come from coverage_rules() (DB→fallback).
    Windows backslash paths also work because this is a substring check.
    """
    rules = coverage_rules()
    for module, threshold in rules.items():
        if module == "default":
            continue
        if module in file_path:
            return threshold
    return rules["default"]


# Nested loop depth criteria — **hardcoded fallback** (used only when the DB cannot be read).
# The source of truth is normally GCP convention_policies('complexity'), read by policy_store.
COMPLEXITY_RULES: dict[str, int] = {
    "minor_depth": 2,   # 2 nested levels → Minor (O(n²))
    "major_depth": 3,   # 3 or more levels → Major (O(n³)+)
}


def complexity_rules() -> dict[str, int]:
    """Complexity criteria dict. DB (convention_policies) first, hardcoded fallback otherwise.

    Risk 3: policy_store reads the numbers exactly from jsonb (not an LLM). If the DB params have no
    If both 'minor_depth' and 'major_depth' are missing, the data is considered broken and the fallback is used (safe).
    """
    from config import policy_store  # Lazy import (safe module load order)

    params = policy_store.get_params("complexity")
    if isinstance(params, dict) and "minor_depth" in params and "major_depth" in params:
        return params
    return COMPLEXITY_RULES
