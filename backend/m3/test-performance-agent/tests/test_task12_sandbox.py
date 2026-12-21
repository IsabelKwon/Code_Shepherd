"""Task 12: prepare/sandbox.py — TDD for the Docker pytest --cov wrapper.

Reflects 4 pitfalls found earlier:
  1. `rm -f /work/coverage.json` before the container exits (avoids root permission conflicts)
  2. Collect the coverage JSON through the stdout marker (@@@DEV3COVJSON@@@) (the host writes it directly)
  3. Normalize `pytest` → `python -m pytest` (cwd import)
  4. --network bridge + pip install if there are dependencies, --network none otherwise
"""
import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch, call

import pytest

from prepare.sandbox import run_sandbox, _normalize_test_cmd, _detect_install_cmd


# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────

COV_MARKER = "@@@DEV3COVJSON@@@"
SAMPLE_COV = {"totals": {"percent_covered": 20.0}, "files": {}}


def _ok_output(extra: str = "") -> MagicMock:
    """Mocks a successful Docker run: stdout contains the coverage JSON marker."""
    cov_json = json.dumps(SAMPLE_COV)
    stdout = f"some test output\n{COV_MARKER}{cov_json}\n{extra}".encode()
    m = MagicMock()
    m.returncode = 0
    m.stdout = stdout
    m.stderr = b""
    return m


def _ok_no_cov() -> MagicMock:
    """Mocks a successful Docker run: no coverage JSON marker."""
    m = MagicMock()
    m.returncode = 0
    m.stdout = b"some test output\n"
    m.stderr = b""
    return m


# ──────────────────────────────────────────────
# Test 1: normalizes pytest → python -m pytest
# ──────────────────────────────────────────────

def test_normalize_test_cmd_replaces_pytest():
    """The command 'pytest ...' is normalized to 'python -m pytest ...'."""
    result = _normalize_test_cmd("pytest --cov=src --cov-report=json tests/")
    assert result.startswith("python -m pytest")
    assert "--cov=src" in result


def test_normalize_test_cmd_preserves_python_m_pytest():
    """If it is already 'python -m pytest', the start is unchanged (--cov-report=json may be added)."""
    cmd = "python -m pytest --cov=src tests/ --cov-report=json"
    assert _normalize_test_cmd(cmd) == cmd


def test_normalize_test_cmd_adds_cov_report_json():
    """--cov-report=json is added automatically if missing."""
    result = _normalize_test_cmd("python -m pytest --cov=src tests/")
    assert "--cov-report=json" in result


def test_normalize_test_cmd_no_duplicate_cov_report():
    """--cov-report=json is not added twice if it is already there."""
    cmd = "python -m pytest --cov=src --cov-report=json tests/"
    result = _normalize_test_cmd(cmd)
    assert result.count("--cov-report=json") == 1


# ──────────────────────────────────────────────
# Test 2: dependency detection (_detect_install_cmd)
# ──────────────────────────────────────────────

def test_detect_install_cmd_requirements_txt(tmp_path):
    """Returns pip install -q -r requirements.txt if there is a requirements.txt."""
    (tmp_path / "requirements.txt").write_text("requests\n")
    cmd = _detect_install_cmd(str(tmp_path))
    assert cmd is not None
    assert "requirements.txt" in cmd


def test_detect_install_cmd_pyproject(tmp_path):
    """Returns pip install -q -e . if there is a pyproject.toml."""
    (tmp_path / "pyproject.toml").write_text("[project]\nname='test'\n")
    cmd = _detect_install_cmd(str(tmp_path))
    assert cmd is not None
    assert "-e" in cmd or "pip install" in cmd


def test_detect_install_cmd_none_when_no_deps(tmp_path):
    """Returns None if there is no dependency file."""
    result = _detect_install_cmd(str(tmp_path))
    assert result is None


# ──────────────────────────────────────────────
# Test 3: no dependencies → --network none
# ──────────────────────────────────────────────

def test_run_sandbox_network_none_when_no_deps(tmp_path):
    """Without a dependency file, the docker command includes --network none."""
    with patch("prepare.sandbox.subprocess.run", return_value=_ok_no_cov()) as mock_run:
        run_sandbox(str(tmp_path), test_command="pytest --cov=src tests/")

    docker_cmd = mock_run.call_args[0][0]
    assert "--network" in docker_cmd
    idx = docker_cmd.index("--network")
    assert docker_cmd[idx + 1] == "none"


# ──────────────────────────────────────────────
# Test 4: with dependencies → --network bridge
# ──────────────────────────────────────────────

def test_run_sandbox_network_bridge_when_deps(tmp_path):
    """With a requirements.txt, the docker command includes --network bridge."""
    (tmp_path / "requirements.txt").write_text("requests\n")
    with patch("prepare.sandbox.subprocess.run", return_value=_ok_no_cov()) as mock_run:
        run_sandbox(str(tmp_path), test_command="pytest --cov=src tests/")

    docker_cmd = mock_run.call_args[0][0]
    assert "--network" in docker_cmd
    idx = docker_cmd.index("--network")
    assert docker_cmd[idx + 1] == "bridge"


# ──────────────────────────────────────────────
# Test 5: includes rm -f /work/coverage.json (avoids root permission conflicts)
# ──────────────────────────────────────────────

def test_run_sandbox_removes_coverage_json_before_exit(tmp_path):
    """The container sh -c command includes 'rm -f /work/coverage.json'."""
    with patch("prepare.sandbox.subprocess.run", return_value=_ok_no_cov()) as mock_run:
        run_sandbox(str(tmp_path), test_command="pytest --cov=src tests/")

    docker_cmd = mock_run.call_args[0][0]
    full_cmd = " ".join(docker_cmd)
    assert "rm -f /work/coverage.json" in full_cmd


# ──────────────────────────────────────────────
# Test 6: collects the coverage JSON through the stdout marker → the host writes the file
# ──────────────────────────────────────────────

def test_run_sandbox_parses_coverage_from_stdout(tmp_path):
    """Parses the JSON after the @@@DEV3COVJSON@@@ marker, and the host writes coverage.json directly."""
    with patch("prepare.sandbox.subprocess.run", return_value=_ok_output()):
        result = run_sandbox(str(tmp_path), test_command="pytest --cov=src tests/")

    # The return value must include the coverage dict
    assert result.get("coverage") is not None
    assert "totals" in result["coverage"]

    # The host writes {work_dir}/coverage.json directly
    cov_path = tmp_path / "coverage.json"
    assert cov_path.exists()
    data = json.loads(cov_path.read_text())
    assert data["totals"]["percent_covered"] == 20.0


# ──────────────────────────────────────────────
# Test 7: returns coverage=None without a marker
# ──────────────────────────────────────────────

def test_run_sandbox_returns_none_coverage_when_no_marker(tmp_path):
    """Without the marker in stdout, returns coverage=None and creates no file."""
    with patch("prepare.sandbox.subprocess.run", return_value=_ok_no_cov()):
        result = run_sandbox(str(tmp_path), test_command="pytest --cov=src tests/")

    assert result.get("coverage") is None
    assert not (tmp_path / "coverage.json").exists()


# ──────────────────────────────────────────────
# Test 8: docker run includes the required isolation options
# ──────────────────────────────────────────────

def test_run_sandbox_includes_isolation_options(tmp_path):
    """The docker run command includes isolation options such as --rm, --memory, --cpus, -v and -w."""
    with patch("prepare.sandbox.subprocess.run", return_value=_ok_no_cov()) as mock_run:
        run_sandbox(str(tmp_path), test_command="pytest --cov=src tests/")

    docker_cmd = mock_run.call_args[0][0]
    cmd_str = " ".join(docker_cmd)

    assert "--rm" in docker_cmd
    assert "--memory" in cmd_str
    assert "--cpus" in cmd_str
    assert "-v" in docker_cmd
    assert "-w" in docker_cmd


# ──────────────────────────────────────────────
# Test 9: includes the returncode in the result when docker fails
# ──────────────────────────────────────────────

def test_run_sandbox_returns_returncode_on_failure(tmp_path):
    """Even if pytest fails (returncode=1), reports it through returncode in the result dict instead of RuntimeError."""
    fail = MagicMock()
    fail.returncode = 1
    fail.stdout = b"FAILED tests/test_foo.py::test_bar"
    fail.stderr = b""

    with patch("prepare.sandbox.subprocess.run", return_value=fail):
        result = run_sandbox(str(tmp_path), test_command="pytest --cov=src tests/")

    assert result["returncode"] == 1


# ──────────────────────────────────────────────
# Test 10: python -m pytest is used in the final command for test_command
# ──────────────────────────────────────────────

def test_run_sandbox_uses_normalized_command_in_docker(tmp_path):
    """The input 'pytest ...' runs as 'python -m pytest' in the final docker sh -c command."""
    with patch("prepare.sandbox.subprocess.run", return_value=_ok_no_cov()) as mock_run:
        run_sandbox(str(tmp_path), test_command="pytest --cov=src tests/")

    docker_cmd = mock_run.call_args[0][0]
    full_cmd = " ".join(docker_cmd)
    assert "python -m pytest" in full_cmd
