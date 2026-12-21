"""Runs a single demo scene — terminal backup path if Streamlit fails.

Usage: python scripts/run_scene.py fixtures/demo/scene4_hotswap.txt
No eval during a swap — this script is a single run that does not touch the golden set.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv

load_dotenv()

from contracts import ReviewInput
from src.graph import run_review_traced


def main() -> None:
    if len(sys.argv) < 2:
        print("usage: python scripts/run_scene.py <diff-file>")
        sys.exit(1)
    diff = Path(sys.argv[1]).read_text(encoding="utf-8")
    out, trace, _ragas = run_review_traced(ReviewInput(diff=diff, file_paths=[], repo_meta={}))

    print("=== Execution flow ===")
    for r in trace:
        mark = "OK " if r["ok"] else "FAIL"
        print(f"{mark} {r['label']} | {r['summary']} | {r['ms']}ms")

    print("\n=== Verdict ===")
    if out.gap_report:
        print("guideline gap — includes a proposal for a new guideline")
    elif not out.findings:
        print("no findings (normal)")
    for f in out.findings:
        print(f"[{f.rule_id}] {f.verdict} ({f.severity})")
        for line in f.evidence_lines[:2]:
            print(f"  evidence: {line.strip()[:80]}")

    print("\n=== Comment (first 600 characters) ===")
    print(out.comment_md[:600])


if __name__ == "__main__":
    main()
