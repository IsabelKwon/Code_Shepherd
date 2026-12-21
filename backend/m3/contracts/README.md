# contracts/ — Contract Schemas (Do Not Edit · Gate 2)

> **This directory is frozen once Jeonghyeon approves it. If a test fails, fix the code — not the contract.**
> If a change is needed, submit a [Decision Request] package and edit only after explicit approval (no response does not mean approval).
> Current state: **frozen at `SCHEMA_VERSION = 1.0.0`** (gate 2 approved by Jeonghyeon, D1 2026-06-12 — approval includes the additional Finding fields rule_quote, file and reasoning).

## Files

- `schemas.py` — single source of truth. ReviewInput / ReviewOutput / ReviewState / Finding / Chunk / Concept / GapReport / GoldenLabel.

## External Interface (Team Agreement — Brief §1.2, No Changes During the MVP)

- Input: `{diff: str, file_paths: list[str], repo_meta: dict}`
- Output: `{findings: list[Finding], comment_md: str, gap_report: dict | null}`

## Node I/O Contract (Brief §3 — This Table Is the Unit Test Spec)

| # | Node | Input (State fields) | Output (State fields) | Unit test criteria |
|---|---|---|---|---|
| ⓪ | assemble_input | diff, file_paths, repo_meta | pr_context | Sample payload → passes schema validation |
| ① | extract_concepts | pr_context | concepts, queries | Fixed diff → at least 1 key concept + 3 synonyms |
| ② | retrieve | queries | chunks (top-k 5/query, dedup) | The correct rule_id is retrieved from the seed corpus |
| ③ | check_sufficiency | chunks, pr_context | route (+ requery_count) | Empty result → gap, contains the answer → proceed |
| ④ | judge | chunks, pr_context | findings | Violating PR → violation, clean PR → no_violation |
| ⑤ | compose_comment | findings or gap | comment_md / gap_report | Cites rule_id + the quoted text exists in the corpus |

Additional invariants:
- ③ requery happens **at most once** across the whole pipeline — the `requery_count` counter is in State.
- ④ judge includes 3 steps in a single CoT prompt: [inspection plan → clause-to-code comparison → false positive check]. Do not split the node.
- `Finding.rule_quote` must **string-match** the cited Chunk.text, and each line of `Finding.evidence_lines` must string-match the diff (checked by the harness for hallucination).

## Golden Set Label Schema (golden/pr_NNN/label.yaml — Gate 1)

```yaml
expected: [{rule_id: CONV-API-001, verdict: violation}]  # Violating PR
expected: []                                             # Clean PR
expected: gap                                            # Guideline gap PR
```
