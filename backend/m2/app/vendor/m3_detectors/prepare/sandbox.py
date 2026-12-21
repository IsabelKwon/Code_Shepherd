"""prepare/sandbox.py — Docker isolated execution wrapper.

Reflects pitfalls found earlier:
  1. `rm -f /work/coverage.json` before the container exits (avoids root permission conflicts)
  2. Collect the coverage JSON through the stdout marker (@@@DEV3COVJSON@@@) (the host writes it directly)
  3. Normalize `pytest` → `python -m pytest` (cwd import)
  4. --network bridge + pip install if there are dependencies, --network none otherwise

See TECH_SPEC §9.2.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from config import settings

_COV_MARKER = "@@@DEV3COVJSON@@@"


# ──────────────────────────────────────────────
# Public API
# ──────────────────────────────────────────────

def run_sandbox(
    work_dir: str,
    test_command: str = "pytest --cov=src --cov-report=json",
    image: str | None = None,
    timeout: int | None = None,
) -> dict[str, Any]:
    """Runs pytest in a Docker container and returns a result dict.

    Returns:
        {
          "returncode": int,
          "stdout": str,
          "coverage": dict | None,   # coverage JSON collected through the stdout marker
        }
    """
    image = image or settings.SANDBOX_IMAGE
    timeout = timeout or settings.COV_TIMEOUT_S

    normalized_cmd = _normalize_test_cmd(test_command)
    install_cmd = _detect_install_cmd(work_dir)
    has_deps = install_cmd is not None

    # Build the sh -c command that emits the coverage JSON through a stdout marker
    # Order: (pip install &&)? rm -f /work/coverage.json && python -m pytest ... && coverage json -o /dev/stdout
    parts: list[str] = []
    if install_cmd:
        parts.append(install_cmd)
    # A leftover coverage.json written by root cannot be read by the host, so remove it first
    parts.append("rm -f /work/coverage.json")
    parts.append(normalized_cmd)
    # Emit coverage.json through a stdout marker (continue even on failure)
    parts.append(
        f"echo '{_COV_MARKER}' && coverage json -o /dev/stdout 2>/dev/null || true"
    )
    # Open permissions so the host can delete and overwrite every file the container (root) created in the mounted folder
    parts.append("chmod -R 0777 /work 2>/dev/null || true")
    sh_cmd = " && ".join(parts)

    network = "bridge" if has_deps else "none"
    cmd = [
        "docker", "run", "--rm",
        "--network", network,
        "--memory", "512m",
        "--cpus", "1",
        "-v", f"{work_dir}:/work",
        "-w", "/work",
        image,
        "sh", "-c", sh_cmd,
    ]

    result = subprocess.run(cmd, capture_output=True, timeout=timeout)

    stdout_str = result.stdout.decode(errors="replace")
    coverage_data = _extract_coverage(stdout_str)

    # The host writes coverage.json directly (works around the container's root permission conflict)
    if coverage_data is not None:
        cov_path = Path(work_dir) / "coverage.json"
        # An existing file created by the container causes a permission conflict → try to remove it first
        if cov_path.exists():
            try:
                import stat
                cov_path.chmod(stat.S_IWRITE | stat.S_IREAD)
                cov_path.unlink()
            except OSError:
                pass
        try:
            cov_path.write_text(json.dumps(coverage_data), encoding="utf-8")
        except PermissionError:
            # If it still cannot be written, coverage_data is in memory, so write it to a separate path
            alt = Path(work_dir) / "_dev3_coverage.json"
            alt.write_text(json.dumps(coverage_data), encoding="utf-8")
            cov_path = alt

    return {
        "returncode": result.returncode,
        "stdout": stdout_str,
        "coverage": coverage_data,
    }


# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────

def _normalize_test_cmd(cmd: str) -> str:
    """Normalizes pytest → python -m pytest + adds --cov-report=json automatically."""
    # If it starts with 'pytest', replace it with 'python -m pytest'
    stripped = cmd.strip()
    if stripped.startswith("pytest") and not stripped.startswith("python"):
        cmd = "python -m pytest" + stripped[len("pytest"):]

    # Add --cov-report=json if missing
    if "--cov-report=json" not in cmd:
        cmd = cmd.rstrip() + " --cov-report=json"

    return cmd


def _detect_install_cmd(work_dir: str) -> str | None:
    """Returns the pip install command depending on whether there is a dependency file. None otherwise."""
    base = Path(work_dir)
    if (base / "requirements.txt").exists():
        return "pip install -q -r requirements.txt"
    if (base / "pyproject.toml").exists():
        return "pip install -q -e ."
    if (base / "setup.py").exists():
        return "pip install -q -e ."
    if (base / "setup.cfg").exists():
        return "pip install -q -e ."
    return None


def _extract_coverage(stdout: str) -> dict | None:
    """Extracts the JSON after the @@@DEV3COVJSON@@@ marker from stdout."""
    marker = _COV_MARKER
    if marker not in stdout:
        return None
    after = stdout.split(marker, 1)[1].strip()
    if not after:
        return None
    # Remove unneeded text before the start of the JSON ({)
    brace_idx = after.find("{")
    if brace_idx == -1:
        return None
    after = after[brace_idx:]
    decoder = json.JSONDecoder()
    try:
        data, _ = decoder.raw_decode(after)
        return data
    except (json.JSONDecodeError, ValueError):
        return None
