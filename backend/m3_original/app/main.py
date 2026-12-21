"""M3 test verification and performance analysis — real analysis adapter.

The endpoints call run() in test-performance-agent and convert the result to the IssueItem contract.
test-performance-agent owns the analysis logic (run, detectors) — this only adds a "conversion adapter".
"""

import os
import sys
import time
import urllib.request
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI

from shared.contracts import (
    IssueItem,
    IssueSummary,
    M3ReviewRequest,
    M3ReviewResponse,
    M3VerifyRequest,
    M3VerifyResponse,
)
from shared.logging import TraceIDMiddleware, configure_logging

log = structlog.get_logger()

# Sibling agent path (this file: backend/m3/app/main.py)
_M3_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_TP = os.path.join(_M3_ROOT, "test-performance-agent")
_PRC = os.path.join(_M3_ROOT, "pr-comment-agent")
# Avoids clashes of modules with the same name (contracts/main/config) — same pattern as webhook-gateway/agents/dev3_adapter.py
_DEV3_MODS = ("contracts", "main", "config", "config.settings")
# pr-comment-agent also has contracts/config → import it with the same isolation.
_PRC_MODS = ("contracts", "config", "config.settings", "main",
             "aggregator", "llm_refiner", "github_poster")

# Defensive pr_diff (= diff body) fetch — m1 normally sends the body, but a URL (.diff) may also come.
_DIFF_FETCH_TIMEOUT_S = 15


def _resolve_pr_diff(pr_diff: str) -> str:
    """pr_diff is normally the diff body.

    However, if the value starts with 'http' (e.g. https://github.com/owner/repo/pull/4.diff),
    it is fetched once and replaced with the body. The analyzer (parse_diff) expects the body, not a URL.
    If the fetch fails, honestly returns an empty string (never makes up a diff).
    """
    s = (pr_diff or "").strip()
    if not s.lower().startswith("http"):
        return pr_diff  # Already the body — use as-is
    try:
        req = urllib.request.Request(
            s,
            headers={"User-Agent": "code-shepherd-m3", "Accept": "application/vnd.github.v3.diff"},
        )
        with urllib.request.urlopen(req, timeout=_DIFF_FETCH_TIMEOUT_S) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001 — any network/HTTP failure honestly becomes an empty result
        log.warning("m3.diff.fetch_failed", url=s, error=str(exc))
        return ""


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging()
    yield


app = FastAPI(title="code-shepherd m3-verify", version="0.1.0", lifespan=lifespan)
app.add_middleware(TraceIDMiddleware)


def _analyze_pr(payload: M3VerifyRequest):
    """Runs clone → dev3.run and returns the list of AgentOutputs.

    Without repo (clone_url) info, analysis is impossible → None (never makes up results).
    Clashes of modules with the same name are avoided with sys.path/sys.modules isolation + lazy imports inside functions.
    """
    if not payload.clone_url:
        log.info(
            "m3.analyze.skip",
            reason="clone_url missing — cannot analyze, returning empty issues",
            task_id=payload.task_id,
        )
        return None

    for m in _DEV3_MODS:
        sys.modules.pop(m, None)
    # Force _TP to the front of sys.path — pr-comment-agent (_PRC) has a contracts module too, so
    # depending on the order, 'from contracts import Dev3Input' could resolve to the wrong package.
    while _TP in sys.path:
        sys.path.remove(_TP)
    sys.path.insert(0, _TP)
    work_dir = None
    try:
        from contracts import Dev3Input, Developer, RepoInfo

        repo = RepoInfo(clone_url=payload.clone_url, commit_sha=payload.commit_sha or "")
        dev_id = payload.developer.id if payload.developer else "junior"
        inp = Dev3Input(
            task_id=payload.task_id,
            scan_id=0,
            pr_id=payload.pr_id,
            pr_diff=_resolve_pr_diff(payload.pr_diff),
            repo=repo,
            developer=Developer(id=dev_id),
        )
        work_dir = _dev3_prepare_repo(repo)
        _dev3_measure_coverage(work_dir)  # Create coverage.json (TEST-001/004 are skipped without it)
        return _dev3_run(inp, work_dir)
    finally:
        for m in _DEV3_MODS:
            sys.modules.pop(m, None)
        if work_dir:
            import shutil

            shutil.rmtree(work_dir, ignore_errors=True)


def _dev3_prepare_repo(repo):
    """clone seam — calls prepare_repo in test-performance-agent/prepare/repo.py.

    Split into its own function so tests can monkeypatch it (captures RepoInfo without a real clone).
    _TP must be in sys.path at call time (guaranteed by _analyze_pr).
    """
    from prepare.repo import prepare_repo

    return prepare_repo(repo)


def _dev3_run(dev3_input, work_dir):
    """run seam — calls run in test-performance-agent/main.py.

    Split into its own function so tests can monkeypatch it (captures Dev3Input + injects a fake AgentOutput).
    """
    import main as dev3_main

    return dev3_main.run(dev3_input, work_dir)


def _dev3_measure_coverage(work_dir: str) -> None:
    """coverage seam — measures pytest --cov in the Docker sandbox → writes work_dir/coverage.json.

    test_verification (coverage TEST-001, missing_funcs TEST-004) works only when coverage.json
    exists. run() only 'reads' that file, so it is created here right after the clone.
    Same approach as webhook-gateway/agents/dev3_adapter.py: the host may not be able to read files created by
    the container (root), so the host itself writes the coverage dict that run_sandbox collected
    through the stdout marker. 'Any' failure, such as Docker being unavailable, is swallowed by try/except
    and only coverage is honestly skipped (never makes up coverage).
    """
    try:
        import json as _json
        from prepare.sandbox import run_sandbox

        res = run_sandbox(work_dir)
        cov = res.get("coverage")
        if not cov:
            log.info("m3.coverage.skip", reason="coverage could not be collected — TEST-001/004 may be missed")
            return
        cov_path = os.path.join(work_dir, "coverage.json")
        try:
            if os.path.exists(cov_path):
                os.remove(cov_path)  # Remove container leftovers (avoids permission conflicts)
        except OSError:
            pass
        with open(cov_path, "w", encoding="utf-8") as f:
            _json.dump(cov, f)
        log.info(
            "m3.coverage.measured",
            percent=cov.get("totals", {}).get("percent_covered", 0),
        )
    except Exception as exc:  # noqa: BLE001 — on any failure, such as no Docker, skip only coverage
        log.warning("m3.coverage.skip", error=f"{type(exc).__name__}: {exc}")


_SEV_KEY = {"Critical": "critical", "Major": "major", "Minor": "minor"}


def _build_response(payload: M3VerifyRequest, agent: str) -> M3VerifyResponse:
    """Picks only the selected agent's issues, converts them to IssueItem + severity count summary."""
    t0 = time.time()
    outputs = _analyze_pr(payload)

    issues: list[IssueItem] = []
    if outputs:
        for o in outputs:
            if o.agent != agent:
                continue
            for i in o.issues:
                # Map only the IssueItem contract fields — keyword/code_context/rag_context etc. are dropped.
                issues.append(
                    IssueItem(
                        severity=i.severity,
                        line=i.line,
                        file=i.file,
                        message=i.message,
                        rule_id=i.rule_id,
                        suggestion=i.suggestion,
                    )
                )

    counts = {"critical": 0, "major": 0, "minor": 0}
    for it in issues:
        counts[_SEV_KEY[it.severity]] += 1

    return M3VerifyResponse(
        task_id=payload.task_id,
        agent=agent,
        issues=issues,
        summary=IssueSummary(**counts),
        execution_ms=int((time.time() - t0) * 1000),
    )


@app.get("/health")
async def health():
    return {"status": "ok", "service": "m3-verify"}


@app.post("/verify/tests", response_model=M3VerifyResponse)
async def verify_tests(payload: M3VerifyRequest) -> M3VerifyResponse:
    """Returns the agent=='test_verification' issues from the run() result."""
    return _build_response(payload, "test_verification")


@app.post("/analyze/performance", response_model=M3VerifyResponse)
async def analyze_performance(payload: M3VerifyRequest) -> M3VerifyResponse:
    """Returns the agent=='performance' issues from the run() result."""
    return _build_response(payload, "performance")


# ════════════════════════════════════════════════════════════════════
# /review — aggregate 4 results → verdict → comment → post → save.
# The sibling agents (pr-comment-agent, test-performance-agent) own the analysis/comment logic.
# This is only "assembly + endpoints". External dependencies (LLM, GitHub, DB) are split into seams so
# tests can monkeypatch them, and without keys/tokens it honestly falls back or skips.
# ════════════════════════════════════════════════════════════════════

import contextlib  # noqa: E402


def _load_env_file(path: str) -> None:
    """Loads the sibling .env (GITHUB_TOKEN, GOOGLE_API_KEY) with setdefault. The values are not in the code/git."""
    if not os.path.exists(path):
        return
    try:
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())
    except OSError:
        pass


@contextlib.contextmanager
def _prc_isolation():
    """sys.path/sys.modules isolation for importing pr-comment-agent modules without name clashes.

    Forces _PRC to the front of sys.path — test-performance-agent (_TP) also has contracts/config, so
    if persist/get etc. have already put _TP first, 'from contracts import CombinedIssue' resolves to
    the wrong package and raises ImportError. This makes _PRC take priority regardless of call order.
    """
    for m in _PRC_MODS:
        sys.modules.pop(m, None)
    while _PRC in sys.path:
        sys.path.remove(_PRC)
    sys.path.insert(0, _PRC)
    _load_env_file(os.path.join(_PRC, ".env"))
    try:
        yield
    finally:
        for m in _PRC_MODS:
            sys.modules.pop(m, None)


def _collect_outputs(payload: M3ReviewRequest) -> list[dict]:
    """Converts the 4 module results (M2/M3 Response) to a flat list of {agent, issues[]} dicts."""
    outputs: list[dict] = []
    for result in (
        payload.static_analysis,
        payload.security_scan,
        payload.test_verification,
        payload.performance,
    ):
        if result is None:
            continue
        outputs.append(
            {
                "agent": result.agent,
                "issues": [
                    {
                        "severity": i.severity,
                        "file": i.file or "",
                        "line": i.line,
                        "message": i.message,
                        "rule_id": i.rule_id or "",
                        "suggestion": i.suggestion or "",
                    }
                    for i in result.issues
                ],
            }
        )
    return outputs


def _review_aggregate(outputs: list[dict]) -> tuple[str, list[dict]]:
    """Reuses the pr-comment-agent aggregator → (verdict, combined_issues[dict])."""
    with _prc_isolation():
        from aggregator import aggregate
        from contracts import AgentOutput, Issue

        agent_outputs = [
            AgentOutput(
                task_id="review",
                scan_id=0,
                pr_id="",
                agent=o["agent"],
                issues=[Issue(**i) for i in o["issues"]],
            )
            for o in outputs
        ]
        combined, verdict, _summary = aggregate(agent_outputs)
        combined_dicts = [
            {
                "severity": c.severity,
                "file": c.file,
                "line": c.line,
                "message": c.message,
                "rule_id": c.rule_id,
                "suggestion": c.suggestion,
                "source_agent": c.source_agent,
                "rag_context": c.rag_context,
            }
            for c in combined
        ]
        return verdict, combined_dicts


def _review_refine(combined: list[dict], verdict: str, skill_level: str) -> str:
    """Reuses the pr-comment-agent llm_refiner → comment body. Heuristic fallback without an LLM key."""
    with _prc_isolation():
        from contracts import CombinedIssue
        from llm_refiner import _heuristic_refine, refine

        issues = [CombinedIssue(**c) for c in combined]
        try:
            return refine(issues, verdict, skill_level)
        except Exception as exc:  # noqa: BLE001 — an LLM call failure honestly falls back to heuristics
            log.warning("m3.review.refine_fallback", error=f"{type(exc).__name__}: {exc}")
            return _heuristic_refine(issues, verdict)


def _gh_post(owner: str, repo: str, pr_number: int, body: str) -> dict:
    """Reuses the pr-comment-agent github_poster — tries to really post (or dry_run without a token)."""
    with _prc_isolation():
        from github_poster import post_comment

        return post_comment("", body, owner=owner, repo=repo, pr_num=pr_number)


def _review_post_comment(owner: str, repo: str, pr_number: int, body: str) -> dict:
    """Posts the comment to GitHub. Honestly skips without a token or on failure (never fakes a post).

    Returns: {"posted": bool, "url": str|None, "reason": str}
    - really posts only when mode=='github' → posted True + issuecomment URL.
    - dry_run/skipped/exception → posted False + reason (does not raise).
    """
    if not body.strip():
        return {"posted": False, "url": None, "reason": "empty comment"}
    try:
        res = _gh_post(owner, repo, pr_number, body)
    except Exception as exc:  # noqa: BLE001 — any posting error, such as an auth failure, is honestly skipped
        log.warning("m3.review.post_failed", error=f"{type(exc).__name__}: {exc}")
        return {"posted": False, "url": None, "reason": str(exc)}

    if res.get("mode") == "github":
        cid = res.get("comment_id")
        url = f"https://github.com/{owner}/{repo}/pull/{pr_number}#issuecomment-{cid}"
        return {"posted": True, "url": url, "reason": "github"}

    reason = res.get("reason") or res.get("mode") or "skipped"
    log.info("m3.review.post_skipped", reason=reason)
    return {"posted": False, "url": None, "reason": reason}


def _review_persist(owner, repo, pr_number, verdict, comment, issues) -> bool:
    """Reuses test-performance-agent persist → saves to review_results. Does not raise on failure."""
    if _TP not in sys.path:
        sys.path.insert(0, _TP)
    try:
        import persist as dev3_persist

        dev3_persist.save_review(owner, repo, pr_number, verdict, comment, issues)
        return True
    except Exception as exc:  # noqa: BLE001 — on any failure, such as the DB being unavailable, honestly skip only the save
        log.warning("m3.review.persist_failed", error=f"{type(exc).__name__}: {exc}")
        return False
    finally:
        sys.modules.pop("persist", None)


def _get_stored_review(owner: str, repo: str, pr_number: int):
    """Returns the saved review result dict (None if there is none). Does not raise if the lookup fails."""
    if _TP not in sys.path:
        sys.path.insert(0, _TP)
    try:
        import persist as dev3_persist

        return dev3_persist.get_review(owner, repo, pr_number)
    except Exception as exc:  # noqa: BLE001
        log.warning("m3.review.get_failed", error=f"{type(exc).__name__}: {exc}")
        return None
    finally:
        sys.modules.pop("persist", None)


@app.post("/review", response_model=M3ReviewResponse)
async def review(payload: M3ReviewRequest) -> M3ReviewResponse:
    """4 results → verdict → comment → post to GitHub → save to DB → M3ReviewResponse."""
    owner, _, repo = payload.repository.partition("/")

    outputs = _collect_outputs(payload)
    verdict, combined = _review_aggregate(outputs)

    skill = payload.developer.skill_level if payload.developer else "junior"
    comment_body = _review_refine(combined, verdict, skill)

    post = _review_post_comment(owner, repo, payload.pr_number, comment_body)
    persisted = _review_persist(
        owner, repo, payload.pr_number, verdict, comment_body, combined
    )

    log.info(
        "m3.review.done",
        task_id=payload.task_id,
        repository=payload.repository,
        pr_number=payload.pr_number,
        verdict=verdict,
        comment_posted=post["posted"],
        persisted=persisted,
    )
    return M3ReviewResponse(
        task_id=payload.task_id,
        pr_id=payload.pr_id,
        verdict=verdict,
        comment_posted=post["posted"],
        comment_url=post["url"],
        persisted=persisted,
    )


@app.get("/review/{owner}/{repo}/{pr_number}")
async def get_review(owner: str, repo: str, pr_number: int):
    """Returns the saved {verdict, comment, issues}. If there is none, an empty result with found=False (200)."""
    stored = _get_stored_review(owner, repo, pr_number)
    base = {"owner": owner, "repo": repo, "pr_number": pr_number}
    if not stored:
        return {**base, "found": False, "verdict": None, "comment": "", "issues": []}
    return {**base, "found": True, **stored}
