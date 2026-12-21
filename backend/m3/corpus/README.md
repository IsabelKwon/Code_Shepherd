# corpus/ — Mini KMS Convention Corpus (Written in Session C, Reviewed for Realism by Jeonghyeon)

5~8 Markdown rule documents. **No generic best practices** — each is written as a
"rule specific to our company", motivated by a fictional internal incident. Rules may deliberately
differ from global standards (that is the core of the differentiator demo:
"a general code review AI uses the world's standards; this agent uses our company's").

## Document Template (Proposed Team KMS Format — Brief §1.3)

The corpus documents are in Korean, so the template below keeps the Korean field names and section headings.
In order: severity, background (incident history), §1 rule, §2 correct example, §3 incorrect example, §4 exceptions.

```markdown
# [rule_id] Rule title
- severity: Major | Minor | Info
- 배경(사고 이력): YYYY-MM, 1~3 sentences on the incident that led to this rule

## §1 규칙
(Clause body — the judge quotes this, so write clear declarative sentences)

## §2 올바른 예시
```python ...```

## §3 잘못된 예시
```python ...```

## §4 예외 조항
(If none, write "예외 없음" ("no exceptions"). Otherwise state the excluded paths/situations — the basis for the false positive avoidance scene)
```

## Writing Rules

- Chunks are split per § (ingestion). Make only one claim per §.
- rule_id is `CONV-<domain>-NNN` (e.g. CONV-API-001). The golden set's label.yaml references this id.
- **Scene mapping is required**: word the rule for scenes 1 and 4 (no synchronous HTTP inside async → httpx required) so that
  changing the single line "httpx → aiohttp" in the body flips the verdict during the hot swap.
- The rule for scene 2 must have a §4 exception clause (batch paths such as scripts/ are excluded).
- For scene 3 (guideline gap), deliberately leave some pattern areas not covered by any rule.

For the 8 draft candidate rules and fictional incident histories, see the table in docs/PRD.md §6.

## Final Corpus — Demo Scene Mapping (D1 Session C, With Jeonghyeon's Review Applied: All 8 Adopted)

| rule_id | File | severity | Scene | Review notes |
|---|---|---|---|---|
| CONV-API-001 | external_api.md | Major | 1·2·4 | The last line of §1 is the one line to hot-swap (`httpx.AsyncClient` → `aiohttp.ClientSession`) |
| CONV-TIME-002 | time_handling.md | Major | Backup violation | — |
| CONV-LOG-003 | logging.md | Major | Backup violation | — |
| CONV-DB-004 | db_query.md | Major | Linked to AST stretch goal | Fix instruction points to the internal API: `repo.bulk_fetch()` (Jeonghyeon's review). Violation definition unchanged |
| CONV-DEP-005 | js_deps.md | Minor | Corpus realism | §1 states JS/TS only — citing it on a Python PR is a hallucination (checked by the harness) |
| CONV-ERR-006 | error_handling.md | Major | Backup violation | Existing `errors.report` unchanged |
| CONV-CFG-007 | config_env.md | Minor | Clean variant (pr_010) | — |
| CONV-SQL-008 | sql_binding.md | Major | Violation variant (pr_005) | Fix instruction points to the internal API: `db.safe_query()` (Jeonghyeon's review). Violation definition unchanged |

- **Intentional guideline gap areas (scene 3)**: running subprocesses/external commands, random number and token generation. Adding
  rules in these areas later breaks the gap labels of golden pr_011 and pr_012 — tied to the golden set (gate 1).
- Hot swap demo (scene 4) steps: change `httpx.AsyncClient` in the last line of external_api.md §1 to
  `aiohttp.ClientSession` → `make reindex` → rerun pr_008 → the verdict flips from clean to violation.
