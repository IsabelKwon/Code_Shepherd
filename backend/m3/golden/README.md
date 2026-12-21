# golden/ — Golden Set (Gate 1: Do Not Edit After Labels Are Finalized)

> **This directory is frozen after Jeonghyeon checks every label. If eval fails, fix the code — not the golden set.**
> Changing, adding or deleting labels requires a [Decision Request] and explicit approval.

## Structure (Brief §4.1)

```
golden/
  pr_001/
    diff.patch        # unified diff
    files/            # Full text of changed files (after applying the diff)
    label.yaml        # GoldenLabel schema from contracts/README.md
```

## Composition (12 PRs — Drafted in Session C → Fully Reviewed by Jeonghyeon)

| Category | Count | Expected label | Purpose |
|---|---|---|---|
| Violation | 6 | `expected: [{rule_id, verdict: violation}]` | Denominator for the detection rate ("6/6") |
| Clean via exception clause | 1 | `expected: []` | Demo of false positive avoidance (scene 2) |
| Ordinary clean | 3 | `expected: []` | Denominator for 0 false positives |
| Guideline gap | 2 | `expected: gap` | Demo of honest reporting (scene 3) |

Note: the 12-PR composition above is **approved** (Jeonghyeon, D1 2026-06-12 — resolves the 11↔12 mismatch in brief §4.1 as 12).
The **expected label of each PR is finalized only after Jeonghyeon's full review** (gate 1) — until then, labels are drafts.
