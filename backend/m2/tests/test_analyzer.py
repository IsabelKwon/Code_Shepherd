"""analyzer unit tests — checks the tool output mapping with a subprocess Mock.

Must pass without pylint/bandit actually installed (root guide §13).
"""

import json
from types import SimpleNamespace
from unittest.mock import patch

from app import analyzer
from app.analyzer import _parse_diff, analyze

PY_DIFF = """diff --git a/src/db.py b/src/db.py
--- a/src/db.py
+++ b/src/db.py
@@ -0,0 +1,3 @@
+def q(name):
+    return f"SELECT * FROM users WHERE name = '{name}'"
+
"""


def _fake_proc(stdout: str):
    return SimpleNamespace(stdout=stdout, stderr="", returncode=1)


def test_parse_diff_reconstructs_post_image():
    files = _parse_diff(PY_DIFF)
    assert "src/db.py" in files
    content = files["src/db.py"]
    assert "def q(name):" in content
    assert "SELECT * FROM users" in content


def test_parse_diff_skips_deleted_file():
    deleted = (
        "diff --git a/gone.py b/gone.py\n"
        "--- a/gone.py\n"
        "+++ /dev/null\n"
        "@@ -1 +0,0 @@\n"
        "-print('x')\n"
    )
    assert _parse_diff(deleted) == {}


def test_empty_diff_returns_empty_result():
    issues, summary, ms = analyze("", "static_analysis")
    assert issues == []
    assert summary.critical == summary.major == summary.minor == 0
    assert ms >= 0


def test_security_maps_bandit_output_and_summary():
    bandit_json = json.dumps(
        {
            "results": [
                {
                    "issue_severity": "HIGH",
                    "line_number": 2,
                    "filename": "src/db.py",
                    "issue_text": "Possible SQL injection",
                    "test_id": "B608",
                    "more_info": "https://bandit.example/B608",
                }
            ]
        }
    )

    def fake_run(cmd, cwd, capture_output, text, timeout):
        if "bandit" in cmd:
            return _fake_proc(bandit_json)
        return _fake_proc("")  # semgrep etc. → empty output

    with patch.object(analyzer.subprocess, "run", side_effect=fake_run), patch.object(
        analyzer, "_resolve_semgrep", return_value=["semgrep"]
    ):
        issues, summary, _ = analyze(PY_DIFF, "security_scan")

    assert len(issues) == 1
    issue = issues[0]
    assert issue.severity == "Critical"
    assert issue.rule_id == "SEC-B608"
    assert issue.file == "src/db.py"
    assert summary.critical == 1


def test_static_maps_pylint_output():
    pylint_json = json.dumps(
        [
            {
                "type": "error",
                "line": 1,
                "path": "src/db.py",
                "message": "undefined name",
                "message-id": "E0602",
                "symbol": "undefined-variable",
            }
        ]
    )

    def fake_run(cmd, cwd, capture_output, text, timeout):
        if "pylint" in cmd:
            return _fake_proc(pylint_json)
        return _fake_proc("")  # radon → empty output

    with patch.object(analyzer.subprocess, "run", side_effect=fake_run):
        issues, summary, _ = analyze(PY_DIFF, "static_analysis")

    assert any(i.rule_id == "SA-E0602" and i.severity == "Critical" for i in issues)
    assert summary.critical == 1


def test_missing_tool_is_graceful_skip():
    with patch.object(analyzer.subprocess, "run", side_effect=FileNotFoundError):
        issues, summary, _ = analyze(PY_DIFF, "static_analysis")
    assert issues == []
    assert summary.major == 0


# ── code snippet / function / framework extraction ──

FW_DIFF = """diff --git a/src/app.py b/src/app.py
--- a/src/app.py
+++ b/src/app.py
@@ -0,0 +1,5 @@
+from fastapi import FastAPI
+
+def create_app():
+    app = FastAPI()
+    return app
"""


def test_code_for_issue_extracts_snippet_and_context():
    code_map = analyzer.extract_code_map(FW_DIFF)
    snippet, context = analyzer.code_for_issue(code_map, "src/app.py", 4)
    assert snippet.strip() == "app = FastAPI()"
    assert "def create_app():" in context  # Includes surrounding context


def test_code_for_issue_out_of_range_is_none():
    code_map = analyzer.extract_code_map(FW_DIFF)
    assert analyzer.code_for_issue(code_map, "src/app.py", 999) == (None, None)
    assert analyzer.code_for_issue(code_map, "nope.py", 1) == (None, None)


def test_function_at_finds_enclosing_def():
    code_map = analyzer.extract_code_map(FW_DIFF)
    assert analyzer.function_at(code_map, "src/app.py", 4) == "create_app"
    assert analyzer.function_at(code_map, "src/app.py", 3) == "create_app"  # The def line itself


def test_function_at_module_level_is_none():
    code_map = analyzer.extract_code_map(FW_DIFF)
    assert analyzer.function_at(code_map, "src/app.py", 1) is None  # import line


def test_framework_in_detects_fastapi():
    code_map = analyzer.extract_code_map(FW_DIFF)
    assert analyzer.framework_in(code_map, "src/app.py") == "FastAPI"


def test_pylint_suggestion_maps_to_korean():
    assert analyzer._pylint_suggestion("missing-module-docstring", "Missing module docstring") == (
        "모듈 최상단에 docstring을 추가하세요."
    )
    # Unregistered symbol → Korean fallback sentence
    fb = analyzer._pylint_suggestion("some-unknown-rule", "Some message")
    assert fb.endswith("수정하세요.")
    assert "pylint:" not in fb


def test_bandit_suggestion_maps_to_korean():
    assert "MD5" in analyzer._bandit_suggestion("B324", "Use of weak MD5 hash")
    assert "파라미터 바인딩" in analyzer._bandit_suggestion("B608", "sql")
    # Unregistered → Korean fallback
    fb = analyzer._bandit_suggestion("B999", "Some risk")
    assert fb.endswith("수정하세요.")


def test_semgrep_suggestion_maps_to_korean():
    assert "SQL" in analyzer._semgrep_suggestion("python.lang.security.sql-injection", "")
    assert "XSS" in analyzer._semgrep_suggestion("rules.xss.reflected", "")
    # No match → Korean fallback
    fb = analyzer._semgrep_suggestion("some.unknown.rule", "Generic finding")
    assert fb.endswith("수정하세요.")
