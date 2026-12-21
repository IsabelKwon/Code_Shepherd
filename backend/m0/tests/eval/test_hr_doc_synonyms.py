"""
TDD Cycle 3: improve tag matching for HR/legal documents

Problem:
  - docx_02 (취업규칙): the actual tags include '인사정책' but do not match golden '근로조건', 'HR' etc.
  - No '인사정책' ↔ 'HR' synonym
  - Missing synonyms for HR legal terms such as '근로조건', '임금', '휴가', '복무', '징계', '퇴직'

Goal:
  - Link 인사정책 / 인사규정 → HR synonyms
  - Link 채용 / 채용관리 → recruitment synonyms
  - Link 임금 / 급여 → salary synonyms
  - Link 복무 / 복무규정 → workrule synonyms
  - Link 징계 → discipline synonym
  - Link 취업규칙 → employmentrule synonym (both ways)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pytest
from run_eval import _terms_match, compute_tags_metrics


# ---------------------------------------------------------------------------
# Cycle 3 RED: HR term synonyms — should fail for now
# ---------------------------------------------------------------------------

class TestHRDocumentSynonyms:
    """Improve tag matching for HR/legal documents."""

    def test_인사정책_matches_hr(self):
        """인사정책 (actual) must match HR (golden)."""
        assert _terms_match("인사정책", "HR") is True

    def test_hr_matches_인사정책(self):
        """HR (golden) must match 인사정책 (actual) in both directions."""
        assert _terms_match("HR", "인사정책") is True

    def test_인사규정_matches_hr(self):
        """인사규정 (actual) must match HR (golden)."""
        assert _terms_match("인사규정", "HR") is True

    def test_임금_matches_salary(self):
        """임금 (golden) must match 급여 (actual)."""
        assert _terms_match("임금", "급여") is True

    def test_복무_matches_복무규정(self):
        """복무 (golden) must match 복무규정 (actual)."""
        assert _terms_match("복무", "복무규정") is True

    def test_채용_matches_채용관리(self):
        """채용 (golden) must match 채용관리 (actual)."""
        assert _terms_match("채용", "채용관리") is True


class TestDocx02TagsScenario:
    """Reproduces the DOCX HR document failure case — checks the F1 improvement after Cycle 3."""

    # Golden (expected) — docx_02 employment rules
    EXPECTED = ["취업규칙", "근로조건", "휴가", "복무", "임금", "징계", "퇴직", "HR", "채용"]
    # Actual (pipeline output) — current Stage 5 output
    ACTUAL = ["취업규칙", "근로조건", "인사정책", "온보딩", "정보보안", "교육시스템", "AI 도구 활용", "RAG"]

    def test_hr_synonym_improves_docx02_f1(self):
        """After adding the 인사정책↔HR synonym, DOCX F1 must be above 0.35."""
        recall, precision = compute_tags_metrics(self.EXPECTED, self.ACTUAL)
        f1 = 2 * recall * precision / (recall + precision) if (recall + precision) > 0 else 0.0
        assert f1 > 0.35, f"DOCX F1 is 0.35 or lower: {f1:.3f} (HR synonyms need to be added)"

    def test_인사정책_counted_as_hr_in_recall(self):
        """인사정책 must match HR and count toward recall."""
        matched_hr = any(_terms_match("HR", a) for a in self.ACTUAL)
        assert matched_hr is True, "인사정책 does not match HR"
