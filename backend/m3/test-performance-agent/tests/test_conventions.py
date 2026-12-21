"""R3 — config/conventions.py TDD tests (RAG design doc §5ⓐ, risk 3).

Quantitative criteria (coverage %) are managed as structured dicts, not parsed from natural language by RAG.
threshold_for(file_path) → returns the in-house criterion based on the module in the file path.
"""
import pytest


def test_payment_module_threshold_90():
    """Payment module → 0.90."""
    from config.conventions import threshold_for
    assert threshold_for("src/payment/billing.py") == 0.90


def test_auth_module_threshold_90():
    """Auth module → 0.90."""
    from config.conventions import threshold_for
    assert threshold_for("src/auth/login.py") == 0.90


def test_legacy_module_threshold_70():
    """Legacy module → 0.70 (a value in the dict, not a dead setting)."""
    from config.conventions import threshold_for
    assert threshold_for("src/legacy/old_api.py") == 0.70


def test_default_threshold_80():
    """Regular file → default 0.80."""
    from config.conventions import threshold_for
    assert threshold_for("src/cart.py") == 0.80


def test_windows_path_separator():
    """Module detection also works with backslash paths (coverage may return Windows paths)."""
    from config.conventions import threshold_for
    assert threshold_for("src\\payment\\billing.py") == 0.90


def test_rules_dict_has_default():
    """COVERAGE_RULES has a default key (guarantees the fallback)."""
    from config.conventions import COVERAGE_RULES
    assert "default" in COVERAGE_RULES
    assert COVERAGE_RULES["default"] == 0.80
