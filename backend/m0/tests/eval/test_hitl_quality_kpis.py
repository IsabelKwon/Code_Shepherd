"""
Unit tests for HITL quality metrics (Precision / Recall / False Pass / False HITL).

In the KMS pipeline, HITL is not something whose rate should be minimized
but a quality safety net that keeps wrong knowledge from being stored.
These tests use the expected_hitl field of golden_dataset to check
how accurately the pipeline routes problem documents to HITL.
"""

from __future__ import annotations

import pytest
from dataclasses import dataclass, field
from typing import Optional


# ---------------------------------------------------------------------------
# Import the needed classes and functions directly from the run_eval module (real dependency)
# ---------------------------------------------------------------------------

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from run_eval import GoldenEntry, PipelineResult, compute_hitl_quality_kpis


# ---------------------------------------------------------------------------
# Fixture helpers
# ---------------------------------------------------------------------------

def _golden(id: str, expected_hitl: bool) -> GoldenEntry:
    return GoldenEntry(
        id=id,
        file=f"documents/{id}.md",
        file_type="md",
        expected_title=None,
        expected_category=None,
        expected_tags=[],
        expected_entities={},
        expected_hitl=expected_hitl,
    )


def _result(golden_id: str, status: str) -> PipelineResult:
    return PipelineResult(
        doc_id=f"doc-{golden_id}",
        golden_id=golden_id,
        title=None,
        category=None,
        tags=[],
        entities={},
        status=status,
        file_type="md",
    )


# ---------------------------------------------------------------------------
# Core scenario tests
# ---------------------------------------------------------------------------

class TestHitlQualityKpis:
    """Verify compute_hitl_quality_kpis()."""

    def test_perfect_case_all_correct(self):
        """Problem document → HITL / normal document → stored. Precision=Recall=1.0."""
        goldens = [
            _golden("good_01", expected_hitl=False),
            _golden("good_02", expected_hitl=False),
            _golden("bad_01", expected_hitl=True),
            _golden("bad_02", expected_hitl=True),
        ]
        results = {
            "good_01": _result("good_01", "stored"),
            "good_02": _result("good_02", "stored"),
            "bad_01":  _result("bad_01", "hitl_pending"),
            "bad_02":  _result("bad_02", "hitl_pending"),
        }
        kpis = compute_hitl_quality_kpis(goldens, results)

        assert kpis["hitl_precision"] == 1.0
        assert kpis["hitl_recall"]    == 1.0
        assert kpis["false_pass_rate"] == 0.0
        assert kpis["false_hitl_rate"] == 0.0

    def test_false_pass_missed_problem_doc(self):
        """Problem document stored without HITL → False Pass Rate = 1.0, Recall = 0.0."""
        goldens = [
            _golden("bad_01", expected_hitl=True),
        ]
        results = {
            "bad_01": _result("bad_01", "stored"),  # missed
        }
        kpis = compute_hitl_quality_kpis(goldens, results)

        assert kpis["hitl_recall"] == 0.0
        assert kpis["false_pass_rate"] == 1.0

    def test_false_hitl_good_doc_sent_to_hitl(self):
        """Normal document routed to HITL → False HITL Rate = 1.0, Precision = 0.0."""
        goldens = [
            _golden("good_01", expected_hitl=False),
        ]
        results = {
            "good_01": _result("good_01", "hitl_pending"),  # excessive HITL
        }
        kpis = compute_hitl_quality_kpis(goldens, results)

        assert kpis["false_hitl_rate"] == 1.0
        # None of those sent to HITL is a real problem, so Precision = 0.0
        assert kpis["hitl_precision"] == 0.0

    def test_partial_recall(self):
        """Only 1 of 2 problem documents goes to HITL → Recall = 0.5."""
        goldens = [
            _golden("bad_01", expected_hitl=True),
            _golden("bad_02", expected_hitl=True),
        ]
        results = {
            "bad_01": _result("bad_01", "hitl_pending"),  # caught
            "bad_02": _result("bad_02", "stored"),         # missed
        }
        kpis = compute_hitl_quality_kpis(goldens, results)

        assert kpis["hitl_recall"] == pytest.approx(0.5)
        assert kpis["false_pass_rate"] == pytest.approx(0.5)
        assert kpis["hitl_precision"] == 1.0  # The 1 sent to HITL is a real problem

    def test_no_expected_hitl_entries_returns_na(self):
        """If golden has no expected_hitl=True, Recall/False Pass are N/A."""
        goldens = [
            _golden("good_01", expected_hitl=False),
            _golden("good_02", expected_hitl=False),
        ]
        results = {
            "good_01": _result("good_01", "stored"),
            "good_02": _result("good_02", "stored"),
        }
        kpis = compute_hitl_quality_kpis(goldens, results)

        assert kpis["hitl_recall"] is None
        assert kpis["false_pass_rate"] is None

    def test_no_hitl_triggered_returns_na_precision(self):
        """If the pipeline never triggers HITL, Precision = N/A."""
        goldens = [
            _golden("good_01", expected_hitl=False),
        ]
        results = {
            "good_01": _result("good_01", "stored"),
        }
        kpis = compute_hitl_quality_kpis(goldens, results)

        assert kpis["hitl_precision"] is None

    def test_missing_result_counted_as_false_pass(self):
        """If pipeline_output has no result, count it as a missed detection → reflected in Recall."""
        goldens = [
            _golden("bad_01", expected_hitl=True),
        ]
        results: dict = {}  # no result

        kpis = compute_hitl_quality_kpis(goldens, results)

        assert kpis["hitl_recall"] == 0.0
        assert kpis["false_pass_rate"] == 1.0

    def test_kpis_contain_required_keys(self):
        """The returned dictionary must contain all 4 metric keys."""
        goldens = [_golden("bad_01", expected_hitl=True)]
        results = {"bad_01": _result("bad_01", "hitl_pending")}

        kpis = compute_hitl_quality_kpis(goldens, results)

        for key in ("hitl_precision", "hitl_recall", "false_pass_rate", "false_hitl_rate"):
            assert key in kpis, f"missing key: {key}"

    def test_stored_partial_counts_as_stored(self):
        """stored_partial counts as HITL not triggered — included in False Pass."""
        goldens = [
            _golden("bad_01", expected_hitl=True),
        ]
        results = {
            "bad_01": _result("bad_01", "stored_partial"),
        }
        kpis = compute_hitl_quality_kpis(goldens, results)

        assert kpis["hitl_recall"] == 0.0
        assert kpis["false_pass_rate"] == 1.0
