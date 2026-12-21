"""Step 7 — generates a Gemini comment (with RAG citations). To be deleted after running.

Reads test-performance-agent/showcase_issues.json (output of showcase steps 1–6),
turns it into CombinedIssues and generates a real Gemini comment with llm_refiner.refine().
If there is a rag_context, the comment cites the in-house guide (R8).
"""
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def _load_key():
    for env in (HERE / ".env", ROOT / "test-performance-agent" / ".env"):
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                if line.startswith("GOOGLE_API_KEY="):
                    v = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if v:
                        os.environ["GOOGLE_API_KEY"] = v
                        return True
    return False


def main():
    has = _load_key()
    from contracts import CombinedIssue
    from llm_refiner import refine

    data = json.loads(
        (ROOT / "test-performance-agent" / "showcase_issues.json")
        .read_text(encoding="utf-8"))
    combined = [
        CombinedIssue(
            severity=i["severity"], file=i.get("file", ""), line=i.get("line"),
            message=i.get("message", ""), rule_id=i.get("rule_id", ""),
            suggestion=i.get("suggestion", ""), source_agent=i.get("_agent", ""),
            rag_context=i.get("rag_context", ""),
        ) for i in data
    ]
    crit = sum(1 for i in combined if i.severity == "Critical")
    major = sum(1 for i in combined if i.severity == "Major")
    verdict = "escalate" if crit >= 1 else ("rework" if major >= 3 else "lgtm")

    print("=" * 64)
    print("[Step 7] Generate the Gemini comment (with RAG citations)")
    print("=" * 64)
    print("① Give Gemini the issues + internal guides (rag_context) to generate a review comment")
    print(f"② Where: Gemini (Google) — free key (loaded={has})")
    n_rag = sum(1 for i in combined if i.rag_context)
    print(f"   {len(combined)} input issues / {n_rag} issues with rag_context / verdict={verdict}")
    comment = refine(combined, verdict, "junior")
    print("③ The actual generated comment (in full):\n")
    print(comment)


if __name__ == "__main__":
    main()
