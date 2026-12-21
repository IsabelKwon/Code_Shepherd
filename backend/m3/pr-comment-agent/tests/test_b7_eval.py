"""B7: checks validation/eval.py + fixtures."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch
import pytest

# Add the path so the validation package can be imported
sys.path.insert(0, str(Path(__file__).parent.parent))

FIXTURES_DIR = Path(__file__).parent.parent / "validation" / "fixtures"
SAMPLE_OUTPUTS = FIXTURES_DIR / "sample_outputs.json"
EXPECTED_VERDICT = FIXTURES_DIR / "expected_verdict.json"
PR_URL = "https://github.com/acme/repo/pull/1"


# ── check that the fixture files exist ────────────────────────────────────────

class TestFixturesExist:
    def test_sample_outputs_file_exists(self):
        assert SAMPLE_OUTPUTS.exists(), "validation/fixtures/sample_outputs.json not found"

    def test_expected_verdict_file_exists(self):
        assert EXPECTED_VERDICT.exists(), "validation/fixtures/expected_verdict.json not found"

    def test_sample_outputs_has_four_entries(self):
        data = json.loads(SAMPLE_OUTPUTS.read_text(encoding="utf-8"))
        assert len(data) == 4, "sample_outputs.json needs 4 AgentOutputs"

    def test_all_same_scan_id(self):
        data = json.loads(SAMPLE_OUTPUTS.read_text(encoding="utf-8"))
        scan_ids = {entry["scan_id"] for entry in data}
        assert len(scan_ids) == 1, "every AgentOutput must have the same scan_id"


# ── check the result of eval.main() ───────────────────────────────────────────

class TestEvalMain:
    """validation.eval.main() reads the fixtures, calls run_review and validates the result."""

    def test_eval_passes_without_exception(self, tmp_path, monkeypatch):
        """eval.main() completes without an exception."""
        monkeypatch.chdir(tmp_path)
        import validation.eval as eval_mod
        eval_mod.main(
            sample_outputs_path=str(SAMPLE_OUTPUTS),
            expected_verdict_path=str(EXPECTED_VERDICT),
            pr_url=PR_URL,
        )

    def test_eval_verdict_matches_expected(self, tmp_path, monkeypatch):
        """The aggregated verdict matches expected_verdict.json."""
        monkeypatch.chdir(tmp_path)
        import validation.eval as eval_mod
        report = eval_mod.main(
            sample_outputs_path=str(SAMPLE_OUTPUTS),
            expected_verdict_path=str(EXPECTED_VERDICT),
            pr_url=PR_URL,
        )
        expected = json.loads(EXPECTED_VERDICT.read_text(encoding="utf-8"))
        assert report.verdict == expected["verdict"]

    def test_eval_issue_counts_match_expected(self, tmp_path, monkeypatch):
        """The number of issues matches issue_count in expected_verdict.json."""
        monkeypatch.chdir(tmp_path)
        import validation.eval as eval_mod
        report = eval_mod.main(
            sample_outputs_path=str(SAMPLE_OUTPUTS),
            expected_verdict_path=str(EXPECTED_VERDICT),
            pr_url=PR_URL,
        )
        expected = json.loads(EXPECTED_VERDICT.read_text(encoding="utf-8"))
        counts = expected["issue_count"]
        assert report.summary.critical == counts["critical"]
        assert report.summary.major == counts["major"]
        assert report.summary.minor == counts["minor"]
        total_issues = report.summary.critical + report.summary.major + report.summary.minor
        assert total_issues == counts["total"]

    def test_dry_run_file_created(self, tmp_path, monkeypatch):
        """Dry-run mode → creates .dry_run_comments/PR-{n}.md."""
        monkeypatch.chdir(tmp_path)
        import validation.eval as eval_mod
        eval_mod.main(
            sample_outputs_path=str(SAMPLE_OUTPUTS),
            expected_verdict_path=str(EXPECTED_VERDICT),
            pr_url=PR_URL,
        )
        dry_run_dir = tmp_path / ".dry_run_comments"
        assert dry_run_dir.exists(), "the .dry_run_comments directory was not created"
        md_files = list(dry_run_dir.glob("*.md"))
        assert len(md_files) >= 1, "no .md file in .dry_run_comments"

    def test_dry_run_file_contains_verdict(self, tmp_path, monkeypatch):
        """The created dry-run file contains the verdict info."""
        monkeypatch.chdir(tmp_path)
        import validation.eval as eval_mod
        report = eval_mod.main(
            sample_outputs_path=str(SAMPLE_OUTPUTS),
            expected_verdict_path=str(EXPECTED_VERDICT),
            pr_url=PR_URL,
        )
        dry_run_dir = tmp_path / ".dry_run_comments"
        md_files = list(dry_run_dir.glob("*.md"))
        if md_files:
            content = md_files[0].read_text(encoding="utf-8")
            assert report.verdict in content or "🤖" in content
