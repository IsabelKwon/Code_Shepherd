"""Evaluation harness - runs the golden set automatically + 4 metrics + automatic hallucination string-match check (owned by session B)

Spec in brief §4:
- `make eval`: run everything → table report (detection rate / false positives / hallucination rate / guideline gap accuracy)
- `make eval-one PR=pr_003` / `make eval-failed`: partial runs (brief §9.2)
- Automatic hallucination check (brief §4.2 - this code is that check):
  · does Finding.rule_id actually exist in corpus/
  · does Finding.rule_quote string-match the rule document (whitespace normalization allowed, no fuzzy matching)
  · does each line of Finding.evidence_lines string-match the diff
- Run record JSON: eval/runs/run_*.json + latest.json (--failed reads latest, partial runs are merged)
- src/config.py fixes temperature to 0. golden/ and contracts/ are read-only (gates 1 and 2).

The pipeline is called only through the contract boundary src.adapters.streamlit_adapter.review()
(does not depend on src internals). If it is not implemented (before D2), cases are recorded as not_implemented.
The full text of changed files in a golden case is passed as repo_meta["files"] = {relative path: content}.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
import traceback
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

import yaml

from contracts import SCHEMA_VERSION, Finding, GoldenLabel, ReviewOutput

REPO_ROOT = Path(__file__).resolve().parent.parent
GOLDEN_DIR = REPO_ROOT / "golden"
RUNS_DIR = REPO_ROOT / "eval" / "runs"

CATEGORY_KR = {"violation": "위반", "normal": "정상", "gap": "지침공백"}


def _default_corpus_dir() -> Path:
    """Follows the single CORPUS_DIR setting in src/config.py (corpus/ if it cannot be imported)."""
    try:
        from src import config
        p = Path(config.CORPUS_DIR)
    except Exception:
        p = Path("corpus")
    return p if p.is_absolute() else REPO_ROOT / p


# ── corpus index ─────────────────────────────────────────────────────────

_RULE_HEADER = re.compile(r"^#\s+\[?(CONV-[A-Z0-9]+-\d+)\]?", re.MULTILINE)
_SECTION_HEADER = re.compile(r"^##\s+(§\S+)[^\n]*$", re.MULTILINE)


def _norm_ws(s: str) -> str:
    """Whitespace normalization - collapses consecutive spaces/newlines into one space. Absorbs notation differences; not fuzzy matching."""
    return " ".join(s.split())


@dataclass
class RuleDoc:
    """One corpus/*.md rule document (the source for rule_quote verification)."""
    rule_id: str
    path: str                  # Relative/absolute path string for citing the source
    text: str                  # Full document text
    norm_text: str             # Whitespace-normalized copy
    sections: dict[str, str]   # {"§1": body, ...} - same unit as the ingestion chunks


def build_corpus_index(corpus_dir: Path | str) -> dict[str, RuleDoc]:
    """corpus/*.md → {rule_id: RuleDoc}. Files without a rule_id header (`# [CONV-XXX-NNN]`) are excluded."""
    corpus_dir = Path(corpus_dir)
    idx: dict[str, RuleDoc] = {}
    if not corpus_dir.is_dir():
        return idx
    for p in sorted(corpus_dir.rglob("*.md")):
        text = p.read_text(encoding="utf-8-sig")
        m = _RULE_HEADER.search(text)
        if not m:
            continue  # Not a rule document, e.g. README
        rule_id = m.group(1)
        if rule_id in idx:
            print(f"[harness] warning: duplicate declaration of {rule_id} - ignoring {p} (the first document wins)")
            continue
        matches = list(_SECTION_HEADER.finditer(text))
        sections = {
            sm.group(1): text[sm.end(): matches[i + 1].start() if i + 1 < len(matches) else len(text)].strip()
            for i, sm in enumerate(matches)
        }
        idx[rule_id] = RuleDoc(rule_id, str(p), text, _norm_ws(text), sections)
    return idx


# ── automatic hallucination check (required by brief §4.2) ────────────────

def verify_finding(finding: Finding, diff: str, corpus_idx: dict[str, RuleDoc]) -> dict:
    """Verifies the citations of one Finding. All string-match - no LLM or fuzzy matching.

    Returns: {rule_id_ok, quote_ok, evidence_ok, ok, matched_section, reasons[]}
    """
    reasons: list[str] = []

    doc = corpus_idx.get(finding.rule_id)
    rule_id_ok = doc is not None
    if not rule_id_ok:
        reasons.append(f"rule_id 미실존: {finding.rule_id}")

    quote = finding.rule_quote.strip()
    quote_ok = False
    matched_section: str | None = None
    if not quote:
        reasons.append("rule_quote 비어 있음")
    elif doc is None:
        reasons.append("rule_quote 검증 불가 (rule_id 미실존)")
    else:
        nq = _norm_ws(quote)
        quote_ok = quote in doc.text or nq in doc.norm_text
        if quote_ok:
            for name, body in doc.sections.items():
                if quote in body or nq in _norm_ws(body):
                    matched_section = name
                    break
        else:
            reasons.append(f"rule_quote 불일치: {finding.rule_id} 문서에 해당 문구 없음")

    norm_diff = _norm_ws(diff)
    bad_lines = [
        line for line in finding.evidence_lines
        if line.strip() and not (line in diff or line.strip() in diff or _norm_ws(line) in norm_diff)
    ]
    evidence_ok = not bad_lines
    reasons.extend(f"evidence 불일치(diff에 없음): {line.strip()[:80]}" for line in bad_lines)

    return {
        "rule_id_ok": rule_id_ok,
        "quote_ok": quote_ok,
        "evidence_ok": evidence_ok,
        "ok": rule_id_ok and quote_ok and evidence_ok,
        "matched_section": matched_section,
        "reasons": reasons,
    }


# ── golden set loader (golden/ is read-only - gate 1) ─────────────────────

@dataclass
class GoldenCase:
    pr_id: str
    path: Path
    diff: str
    file_paths: list[str]      # Parsed from the +++/--- headers of the diff
    files: dict[str, str]      # Full text of changed files under files/ {relative path: content}
    label: GoldenLabel
    category: str              # violation | normal | gap


def _parse_file_paths(diff: str) -> list[str]:
    """Extracts the relative paths of changed files from a unified diff (uses the --- a/ path for deleted files)."""
    paths: list[str] = []
    last_minus: str | None = None
    for raw in diff.splitlines():
        line = raw.rstrip()
        if line.startswith("--- "):
            t = line[4:].strip()
            last_minus = None if t == "/dev/null" else (t[2:] if t.startswith("a/") else t)
        elif line.startswith("+++ "):
            t = line[4:].strip()
            p = last_minus if t == "/dev/null" else (t[2:] if t.startswith("b/") else t)
            if p and p not in paths:
                paths.append(p)
    return paths


def load_golden_cases(golden_dir: Path | str = GOLDEN_DIR) -> list[GoldenCase]:
    golden_dir = Path(golden_dir)
    cases: list[GoldenCase] = []
    if not golden_dir.is_dir():
        return cases
    for d in sorted(golden_dir.iterdir()):
        if not d.is_dir() or not d.name.startswith("pr_"):
            continue
        diff_p, label_p = d / "diff.patch", d / "label.yaml"
        if not diff_p.is_file() or not label_p.is_file():
            raise FileNotFoundError(f"Incomplete golden case: {d.name} needs diff.patch + label.yaml")
        diff = diff_p.read_text(encoding="utf-8-sig")
        label = GoldenLabel(**yaml.safe_load(label_p.read_text(encoding="utf-8-sig")))
        files: dict[str, str] = {}
        files_dir = d / "files"
        if files_dir.is_dir():
            files = {
                f.relative_to(files_dir).as_posix(): f.read_text(encoding="utf-8-sig")
                for f in sorted(files_dir.rglob("*")) if f.is_file()
            }
        category = "gap" if label.expected == "gap" else ("violation" if label.expected else "normal")
        cases.append(GoldenCase(d.name, d, diff, _parse_file_paths(diff), files, label, category))
    return cases


# ── case execution and evaluation ────────────────────────────────────────

ReviewFn = Callable[[GoldenCase], ReviewOutput]


def default_review_fn(case: GoldenCase) -> ReviewOutput:
    """Calls the real pipeline - uses only the contract boundary (streamlit_adapter.review)."""
    from src.adapters.streamlit_adapter import review

    repo_meta = {"source": "golden", "pr_id": case.pr_id, "files": case.files}
    return review(case.diff, case.file_paths, repo_meta)


def evaluate_case(case: GoldenCase, output: ReviewOutput, corpus_idx: dict[str, RuleDoc]) -> dict:
    """Label comparison + hallucination check → case result dict (JSON serializable)."""
    verifies = [
        {"rule_id": f.rule_id, "verdict": f.verdict, **verify_finding(f, case.diff, corpus_idx)}
        for f in output.findings
    ]
    halluc_bad = sum(1 for v in verifies if not v["ok"])
    n_violations = sum(1 for f in output.findings if f.verdict == "violation")
    predicted = list(dict.fromkeys(f.rule_id for f in output.findings if f.verdict == "violation"))
    gap_reported = output.gap_report is not None

    expected_ids = [e.rule_id for e in case.label.expected] if case.category == "violation" else []
    missing = [r for r in expected_ids if r not in predicted]
    extra = [r for r in predicted if r not in expected_ids]

    detected: bool | None = None
    fp_count = 0
    if case.category == "violation":
        detected = not missing
        label_ok = detected and not extra and not gap_reported
    elif case.category == "normal":
        fp_count = n_violations
        label_ok = fp_count == 0 and not gap_reported
    else:  # gap
        label_ok = gap_reported and n_violations == 0

    return {
        "pr_id": case.pr_id,
        "category": case.category,
        "status": "ok",
        "pass": label_ok and halluc_bad == 0,
        "expected": "gap" if case.category == "gap" else expected_ids,
        "predicted_violations": predicted,
        "missing": missing,
        "extra": extra,
        "detected": detected,
        "fp_count": fp_count,
        "gap_expected": case.category == "gap",
        "gap_reported": gap_reported,
        "halluc": {"bad": halluc_bad, "checked": len(verifies), "details": verifies},
        "error": None,
        "findings": [f.model_dump() for f in output.findings],
        "comment_md": output.comment_md,
        "gap_report": output.gap_report.model_dump() if output.gap_report else None,
    }


def _error_result(case: GoldenCase, status: str, message: str, tb: str | None = None) -> dict:
    expected_ids = [e.rule_id for e in case.label.expected] if case.category == "violation" else []
    return {
        "pr_id": case.pr_id,
        "category": case.category,
        "status": status,                # "error" | "not_implemented"
        "pass": False,
        "expected": "gap" if case.category == "gap" else expected_ids,
        "predicted_violations": [],
        "missing": expected_ids,
        "extra": [],
        "detected": False if case.category == "violation" else None,
        "fp_count": 0,
        "gap_expected": case.category == "gap",
        "gap_reported": False,
        "halluc": {"bad": 0, "checked": 0, "details": []},
        "error": message,
        "traceback": tb,
        "findings": [],
        "comment_md": None,
        "gap_report": None,
    }


def run_cases(cases: list[GoldenCase], corpus_idx: dict[str, RuleDoc],
              review_fn: ReviewFn = default_review_fn) -> list[dict]:
    results: list[dict] = []
    for case in cases:
        try:
            output = review_fn(case)
        except NotImplementedError as e:
            results.append(_error_result(case, "not_implemented", f"파이프라인 미구현(D2 통합 전): {e}"))
            continue
        except Exception as e:  # Record failed cases too and continue - classify causes from the run JSON
            results.append(_error_result(case, "error", f"{type(e).__name__}: {e}", traceback.format_exc()))
            continue
        results.append(evaluate_case(case, output, corpus_idx))
    return results


# ── the 4 metrics (brief §4.2) ────────────────────────────────────────────

def compute_metrics(results: list[dict]) -> dict:
    viol = [r for r in results if r["category"] == "violation"]
    norm = [r for r in results if r["category"] == "normal"]
    gap = [r for r in results if r["category"] == "gap"]
    return {
        "detection": {"hit": sum(1 for r in viol if r["detected"]), "total": len(viol)},
        "false_positive": {
            "count": sum(r["fp_count"] for r in norm),
            "normal_prs": len(norm),
            "prs_with_fp": sum(1 for r in norm if r["fp_count"]),
        },
        "hallucination": {
            "bad": sum(r["halluc"]["bad"] for r in results),
            "checked": sum(r["halluc"]["checked"] for r in results),
        },
        "gap": {"hit": sum(1 for r in gap if r["gap_reported"]), "total": len(gap)},
        "errors": sum(1 for r in results if r["status"] != "ok"),
        "all_pass": all(r["pass"] for r in results) if results else True,
    }


# ── run records (eval/runs/ - the source for --failed) ────────────────────

def save_run(results: list[dict], runs_dir: Path | str = RUNS_DIR, partial: bool = False) -> Path:
    """Saves run_<ts>.json + updates latest.json. Partial runs are merged into latest by pr_id."""
    runs_dir = Path(runs_dir)
    runs_dir.mkdir(parents=True, exist_ok=True)

    merged = list(results)
    latest_p = runs_dir / "latest.json"
    if partial and latest_p.is_file():
        prev = {r["pr_id"]: r for r in json.loads(latest_p.read_text(encoding="utf-8"))["results"]}
        prev.update({r["pr_id"]: r for r in results})
        merged = [prev[k] for k in sorted(prev)]

    payload = {
        "contracts_version": SCHEMA_VERSION,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "partial": partial,
        "executed": [r["pr_id"] for r in results],
        "results": merged,
        "metrics": compute_metrics(merged),
    }
    blob = json.dumps(payload, ensure_ascii=False, indent=2)
    run_p = runs_dir / f"run_{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.json"
    run_p.write_text(blob, encoding="utf-8")
    latest_p.write_text(blob, encoding="utf-8")
    return run_p


def load_failed_ids(runs_dir: Path | str = RUNS_DIR) -> list[str]:
    latest_p = Path(runs_dir) / "latest.json"
    if not latest_p.is_file():
        raise FileNotFoundError("No previous run record - run everything first with make eval")
    data = json.loads(latest_p.read_text(encoding="utf-8"))
    return [r["pr_id"] for r in data["results"] if not r["pass"]]


# ── table report ────────────────────────────────────────────────────────

def _w(s: str) -> int:
    """Terminal display width (East Asian full-width characters such as Hangul = 2 columns)."""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in s)


def _pad(s: str, width: int) -> str:
    return s + " " * max(0, width - _w(s))


def _row_of(r: dict) -> list[str]:
    expected = r["expected"]
    expected_s = "gap 보고" if expected == "gap" else (", ".join(expected) or "지적 없음")

    if r["status"] == "not_implemented":
        got_s, verdict = "미구현", "ERROR"
    elif r["status"] == "error":
        got_s, verdict = "ERROR", "ERROR"
    else:
        parts = []
        if r["predicted_violations"]:
            parts.append(", ".join(r["predicted_violations"]))
        if r["gap_reported"]:
            parts.append("gap 보고")
        got_s = " + ".join(parts) or "지적 없음"
        verdict = "PASS" if r["pass"] else "FAIL"

    checked = r["halluc"]["checked"]
    halluc_s = f"{r['halluc']['bad']}/{checked}" if checked else "-"

    notes = []
    if r["missing"]:
        notes.append("누락: " + ", ".join(r["missing"]))
    if r["extra"]:
        notes.append("추가 지적: " + ", ".join(r["extra"]))
    if r["fp_count"]:
        notes.append(f"오탐 {r['fp_count']}건")
    if r["gap_reported"] and not r["gap_expected"]:
        notes.append("gap 오보고")
    if r["gap_expected"] and not r["gap_reported"] and r["status"] == "ok":
        notes.append("gap 미보고")
    for v in r["halluc"]["details"]:
        notes.extend(v["reasons"])
    if r["error"]:
        notes.append(r["error"][:60])

    return [r["pr_id"], CATEGORY_KR[r["category"]], expected_s, got_s, halluc_s, verdict,
            "; ".join(notes)[:100]]


def _fmt_ratio(hit: int, total: int) -> str:
    pct = f" ({hit / total * 100:.0f}%)" if total else ""
    return f"{hit}/{total}{pct}"


def render_report(results: list[dict], metrics: dict) -> str:
    header = ["PR", "분류", "기대", "결과", "환각", "판정", "비고"]
    rows = [_row_of(r) for r in results]
    widths = [max(_w(h), *(_w(row[i]) for row in rows)) if rows else _w(h)
              for i, h in enumerate(header)]

    def line(cells: list[str]) -> str:
        return "  ".join(_pad(c, widths[i]) for i, c in enumerate(cells)).rstrip()

    d, fp, h, g = metrics["detection"], metrics["false_positive"], metrics["hallucination"], metrics["gap"]
    n_pass = sum(1 for r in results if r["pass"])
    out = [
        f"골든셋 평가 리포트 - {len(results)} 케이스 (contracts v{SCHEMA_VERSION})",
        "",
        line(header),
        line(["-" * w for w in widths]),
        *(line(row) for row in rows),
        "",
        "지표 (브리프 §4.2)",
        f"  탐지율          : {_fmt_ratio(d['hit'], d['total'])}",
        f"  오탐            : {fp['count']}건 (정상 PR {fp['normal_prs']}개 중 {fp['prs_with_fp']}개에서)",
        f"  환각률          : {_fmt_ratio(h['bad'], h['checked'])} - rule_id 실존 + rule_quote·evidence string-match",
        f"  지침공백 정확도 : {_fmt_ratio(g['hit'], g['total'])}",
        f"  전체 PASS       : {n_pass}/{len(results)}  |  에러 {metrics['errors']}건",
    ]
    return "\n".join(out)


# ── CLI ─────────────────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    else:
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(
        prog="python -m eval.harness",
        description="골든셋 평가 하네스 - 표 리포트 + 환각 자동검증 + 실행 기록(JSON)",
    )
    ap.add_argument("--only", help="특정 PR 만 실행 (예: pr_003 또는 pr_001,pr_004)")
    ap.add_argument("--failed", action="store_true", help="직전 실행(latest.json) 실패 케이스만 재실행")
    ap.add_argument("--golden-dir", default=str(GOLDEN_DIR), help=argparse.SUPPRESS)
    ap.add_argument("--corpus-dir", default=None, help=argparse.SUPPRESS)
    ap.add_argument("--runs-dir", default=str(RUNS_DIR), help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    corpus_dir = Path(args.corpus_dir) if args.corpus_dir else _default_corpus_dir()
    corpus_idx = build_corpus_index(corpus_dir)
    cases = load_golden_cases(args.golden_dir)
    if not cases:
        print(f"[harness] no PR cases in golden/ ({args.golden_dir}) - this is normal before the session C integration.")
        return 0

    partial = False
    if args.failed:
        try:
            failed = set(load_failed_ids(args.runs_dir))
        except FileNotFoundError as e:
            print(f"[harness] {e}")
            return 2
        if not failed:
            print("[harness] no failed cases in the last run - everything is PASS.")
            return 0
        cases = [c for c in cases if c.pr_id in failed]
        partial = True
    elif args.only:
        wanted = {w.strip() for w in args.only.split(",") if w.strip()}
        unknown = wanted - {c.pr_id for c in cases}
        if unknown:
            print(f"[harness] PRs not in golden/: {', '.join(sorted(unknown))}")
            return 2
        cases = [c for c in cases if c.pr_id in wanted]
        partial = True

    if not corpus_idx:
        print(f"[harness] warning: the corpus is empty ({corpus_dir}) - every citation is counted as a hallucination.")

    try:
        from src.config import TEMPERATURE
        temp_note = f"temperature {TEMPERATURE} (src/config.py)"
    except Exception:
        temp_note = "temperature 0 (src/config.py 고정)"
    print(f"[harness] running {len(cases)} cases - {temp_note}, {len(corpus_idx)} rules\n")

    results = run_cases(cases, corpus_idx)
    run_path = save_run(results, args.runs_dir, partial=partial)

    print(render_report(results, compute_metrics(results)))
    if partial:
        lm = json.loads((Path(args.runs_dir) / "latest.json").read_text(encoding="utf-8"))["metrics"]
        print(
            f"\nCumulative (latest) metrics - detection {lm['detection']['hit']}/{lm['detection']['total']}"
            f", false positives {lm['false_positive']['count']}"
            f", hallucinations {lm['hallucination']['bad']}/{lm['hallucination']['checked']}"
            f", guideline gaps {lm['gap']['hit']}/{lm['gap']['total']}"
        )
    print(f"\n[harness] run record: {run_path}")

    failed_now = [r["pr_id"] for r in results if not r["pass"]]
    if failed_now:
        print(f"[harness] {len(failed_now)} FAIL: {', '.join(failed_now)} - rerun: make eval-failed")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
