"""Golden label grader — computes recall / false_alarm against expected_output.json.

Matching criterion: (rule_id, file) multiset.
  - multiset intersection by rule_id + file → matched
  - recall       = matched / total_expected
  - false_alarm  = (total_output - matched) / total_output
  - PASS: recall >= 0.9 AND false_alarm <= FALSE_ALARM_THRESHOLD(0.10)

NOTE: line numbers are treated as a reference, not an identifier.
  (e.g. PERF-001 has expected=16, actual=18 — matched by rule_id+file)
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

# When run directly as a script, add the project root to sys.path
_ROOT = Path(__file__).parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from config.settings import FALSE_ALARM_THRESHOLD  # noqa: E402
from contracts import AgentOutput  # noqa: E402

_RECALL_PASS_THRESHOLD = 0.9
_AGENT_KEYS = ("test_verification", "performance")


def evaluate(outputs: list[AgentOutput], expected_path: str) -> dict:
    """Compares agent output with golden labels → returns a grading result dict."""
    expected = json.loads(Path(expected_path).read_text(encoding="utf-8"))

    # ── expected issue multiset ─────────────────────
    exp_counters: dict[str, Counter] = {}
    for agent_key in _AGENT_KEYS:
        counter: Counter = Counter()
        for exp in expected.get(agent_key, {}).get("expected_issues", []):
            key = (exp["rule_id"], exp.get("file", "(전체)"))
            counter[key] += 1
        exp_counters[agent_key] = counter

    # ── actual output multiset ──────────────────────
    out_counters: dict[str, Counter] = {}
    total_output = 0
    for output in outputs:
        counter = out_counters.setdefault(output.agent, Counter())
        for issue in output.issues:
            counter[(issue.rule_id, issue.file)] += 1
            total_output += 1

    # ── compute matches ──────────────────────────────
    total_expected = 0
    total_matched = 0
    for agent_key in _AGENT_KEYS:
        exp_c = exp_counters.get(agent_key, Counter())
        out_c = out_counters.get(agent_key, Counter())
        for key, exp_count in exp_c.items():
            total_expected += exp_count
            total_matched += min(exp_count, out_c.get(key, 0))

    recall = total_matched / total_expected if total_expected > 0 else 1.0
    false_alarm = (
        (total_output - total_matched) / total_output if total_output > 0 else 0.0
    )
    passed = recall >= _RECALL_PASS_THRESHOLD and false_alarm <= FALSE_ALARM_THRESHOLD

    return {
        "recall": round(recall, 4),
        "false_alarm": round(false_alarm, 4),
        "total_expected": total_expected,
        "total_output": total_output,
        "total_matched": total_matched,
        "pass": passed,
    }


# ─────────────────────────────────────────────────────────────────────────────
# __main__: loads demo_output.json and grades it
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    from pathlib import Path as P

    demo_path = P("demo_output.json")
    expected_path = P("tests/fixtures/expected_output.json")

    if not demo_path.exists():
        print("demo_output.json not found — run py main.py first")
        raise SystemExit(1)

    raw = json.loads(demo_path.read_text(encoding="utf-8"))
    from contracts import AgentOutput as AO
    agent_outputs = [AO(**item) for item in raw]

    result = evaluate(agent_outputs, str(expected_path))

    print(f"recall      = {result['recall']:.4f}")
    print(f"false_alarm = {result['false_alarm']:.4f}")
    print(f"matched     = {result['total_matched']} / {result['total_expected']} expected")
    print(f"output      = {result['total_output']} issues")
    status = "PASS" if result["pass"] else "FAIL"
    print(f"status      = {status}")

    if not result["pass"]:
        raise SystemExit(1)
